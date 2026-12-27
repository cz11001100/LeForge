"""Local-only quality reports, review drafts and immutable selection snapshots."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..dataset_io.common import encode_jpeg
from ..datasets import _lerobot_cache_root
from .checks import Settings, scan
from .source import Source, embedded_rgb, local_root, revision

router = APIRouter(prefix="/dataset-quality")
_worker = threading.Lock()


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo_id: str
    revision: str


class Scan(Request):
    episode: StrictInt
    settings: Settings = Field(default_factory=Settings)


class Mark(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["pending", "keep", "exclude"]
    note: str = Field(default="", max_length=500)
    start: StrictInt = Field(ge=0)
    stop: StrictInt = Field(gt=0)


class Draft(Request):
    generation: StrictInt = Field(ge=0)


class Review(Draft):
    episodes: dict[int, Mark] = Field(min_length=1)


class Snapshot(Draft):
    name: str = Field(min_length=1, max_length=80)


class Restore(Draft):
    version: StrictInt


class Build(Request):
    version: StrictInt
    target: str


def _check_source(src, expected):
    if src.revision != expected:
        raise HTTPException(409, "源数据已变化，请重新加载质检结果")


@contextmanager
def _source(repo_id, expected=None, *, exclusive=False):
    if exclusive and not _worker.acquire(blocking=False):
        raise HTTPException(409, "已有质检或清洗在进行，请稍后重试")
    try:
        src = Source(local_root(repo_id))
        if expected is not None:
            _check_source(src, expected)
        yield src
    except FileNotFoundError as exc:
        raise HTTPException(404, "未找到本地数据集或所需文件") from exc
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, sqlite3.Error) as exc:
        raise HTTPException(400, f"无法处理数据集 · {exc}") from exc
    finally:
        if exclusive:
            _worker.release()


@contextmanager
def _store():
    # Outside every dataset: review notes must not be included in a Hub upload.
    folder = _lerobot_cache_root().resolve() / ".leforge-quality"
    path = folder / "review.sqlite3"
    if folder.is_symlink() or path.is_symlink():
        raise ValueError("复核目录不支持符号链接")
    folder.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS reports (
              repo TEXT, rev TEXT, episode INTEGER, report TEXT, PRIMARY KEY(repo, rev, episode));
            CREATE TABLE IF NOT EXISTS drafts (
              repo TEXT, rev TEXT, generation INTEGER, marks TEXT, PRIMARY KEY(repo, rev));
            CREATE TABLE IF NOT EXISTS versions (
              id INTEGER PRIMARY KEY, repo TEXT, rev TEXT, name TEXT, created TEXT, marks TEXT);
        """)
        yield db


def _draft(db, key):
    result = db.execute("SELECT generation,marks FROM drafts WHERE repo=? AND rev=?", key).fetchone()
    return (result[0], json.loads(result[1])) if result else (0, {})


def _get_version(db, req):
    row = db.execute(
        "SELECT marks FROM versions WHERE repo=? AND rev=? AND id=?", (req.repo_id, req.revision, req.version)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "未找到与当前数据匹配的清洗版本")
    return json.loads(row[0])


def _versions(db, key):
    rows = db.execute("SELECT id,name,created,marks,rev FROM versions WHERE repo=? ORDER BY id DESC", key[:1])
    result = []
    for version, name, created, marks, rev in rows:
        keep = [m for m in json.loads(marks).values() if m["status"] == "keep"]
        result.append(
            {
                "id": version,
                "name": name,
                "created": created,
                "compatible": key[1] == rev,
                "episodes": len(keep),
                "frames": sum(m["stop"] - m["start"] for m in keep),
            }
        )
    return result


@router.get("")
def overview(repo_id: str):
    with _source(repo_id) as src:
        src.check_index()
        key = repo_id, src.revision
        with _store() as db:
            generation, marks = _draft(db, key)
            reports = {
                ep: json.loads(data)
                for ep, data in db.execute("SELECT episode,report FROM reports WHERE repo=? AND rev=?", key)
            }
            versions = _versions(db, key)
        episodes = [
            {
                "episode": ep,
                "length": row["length"],
                "structure": src.issues[ep],
                "report": reports.get(ep),
                "mark": marks.get(str(ep)),
            }
            for ep, row in src.rows.items()
        ]
        return {
            "revision": src.revision,
            "fps": src.fps,
            "cameras": src.cameras,
            "issues": src.global_issues,
            "episodes": episodes,
            "generation": generation,
            "versions": versions,
        }


@router.post("/scan")
def scan_episode(req: Scan):
    with _source(req.repo_id, req.revision, exclusive=True) as src:
        if req.episode not in src.rows:
            raise HTTPException(404, "未知回合")
        report = scan(src, req.episode, req.settings)
        report["checked_at"] = datetime.now(UTC).isoformat()
        _check_source(src, revision(src.root))
        with _store() as db:
            db.execute(
                "INSERT OR REPLACE INTO reports VALUES (?,?,?,?)",
                (req.repo_id, req.revision, req.episode, json.dumps(report, allow_nan=False)),
            )
        return report


@contextmanager
def _edit(req: Draft):
    with _source(req.repo_id, req.revision) as src, _store() as db:
        db.execute("BEGIN IMMEDIATE")
        key = req.repo_id, req.revision
        generation, marks = _draft(db, key)
        if req.generation != generation:
            raise HTTPException(409, "复核记录已被修改，请刷新后再保存")
        yield src, db, key, marks
        _check_source(src, revision(src.root))


def _save(db, key, generation, marks):
    db.execute("INSERT OR REPLACE INTO drafts VALUES (?,?,?,?)", (*key, generation + 1, json.dumps(marks)))
    return {"generation": generation + 1, "marks": marks}


@router.post("/review")
def review(req: Review):
    with _edit(req) as (src, db, key, marks):
        for ep, mark in req.episodes.items():
            if ep not in src.rows or not mark.start < mark.stop <= src.rows[ep]["length"]:
                raise HTTPException(400, f"第 {ep} 集的裁剪范围无效")
            marks[str(ep)] = mark.model_dump()
        return _save(db, key, req.generation, marks)


@router.post("/versions")
def snapshot(req: Snapshot):
    with _edit(req) as (_, db, key, marks):
        if not req.name.strip() or not any(m["status"] == "keep" for m in marks.values()):
            raise HTTPException(400, "请填写版本名称并至少标记一集保留")
        db.execute(
            "INSERT INTO versions(repo,rev,name,created,marks) VALUES (?,?,?,?,?)",
            (*key, req.name.strip(), datetime.now(UTC).isoformat(), json.dumps(marks)),
        )
        return _versions(db, key)


@router.post("/restore")
def restore(req: Restore):
    with _edit(req) as (_, db, key, _marks):
        return _save(db, key, req.generation, _get_version(db, req))


@router.post("/build")
def build(req: Build):
    from .build import materialize

    with _source(req.repo_id, req.revision, exclusive=True) as src:
        with _store() as db:
            marks = _get_version(db, req)
        try:
            return materialize(src, req.repo_id, req.version, marks, req.target)
        except FileExistsError as exc:
            raise HTTPException(409, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(400, f"生成副本失败 · {exc}") from exc


@router.get("/frame")
def review_frame(repo_id: str, episode: int, camera: str, frame: int, source_revision: str):
    """Review embedded images or step through a codec unsupported by the browser."""
    with _source(repo_id, source_revision) as src:
        if (
            camera not in src.cameras
            or episode not in src.rows
            or not 0 <= frame < src.rows[episode]["length"]
        ):
            raise HTTPException(404, "未知的相机或帧")
        try:
            if src.features[camera]["dtype"] == "image":
                rgb = embedded_rgb(src.table(episode)[camera].iat[frame])
            else:
                with closing(src.frames(episode, camera, seek_frame=frame)) as stream:
                    for stamp, decoded in stream:
                        position = round(stamp * src.fps)
                        if position >= frame:
                            if position != frame:
                                raise ValueError("缺帧")
                            rgb = decoded.to_ndarray(format="rgb24")
                            break
                    else:
                        raise ValueError("缺帧")
            return Response(encode_jpeg(rgb), media_type="image/jpeg", headers={"Cache-Control": "no-store"})
        except Exception as exc:
            raise HTTPException(422, f"第 {frame} 帧无法解码") from exc
