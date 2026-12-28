import React, { useState } from "react";
import { Plus, Check, ChevronsUpDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { cn } from "@/lib/utils";
import { DEFAULT_ROBOT_MODEL, modelKindLabel, modelOptionLabel, useRobotModels } from "@/lib/robotModels";
import type { RobotRecord } from "@/hooks/useRobots";
import RobotModelImportDialog from "@/components/RobotModelImportDialog";

interface RobotSelectorProps {
  selectedName: string | null;
  availableNames: string[];
  records: Record<string, RobotRecord>;
  onSelect: (name: string) => void;
  onCreateNew: (name: string, model?: string) => Promise<boolean>;
  isLoading: boolean;
}

const RobotSelector: React.FC<RobotSelectorProps> = ({
  selectedName,
  availableNames,
  records,
  onSelect,
  onCreateNew,
  isLoading,
}) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");

  const [model,setModel] = useState(DEFAULT_ROBOT_MODEL);
  const { models, refresh: refreshModels } = useRobotModels();
  const [modelImportOpen, setModelImportOpen] = useState(false);
  const trimmed = query.trim();
  const matchesExisting = availableNames.some(
    (n) => n.toLowerCase() === trimmed.toLowerCase()
  );
  const canCreate = trimmed.length > 0 && !matchesExisting;

  const createDisabled = !canCreate;
  const createLabel = matchesExisting
    ? "已存在"
    : trimmed === ""
      ? "新建机器人…"
      : `新建 "${trimmed}"`;

  const robotKindLabel = (name: string): string => {
    const modelId = records[name]?.model || DEFAULT_ROBOT_MODEL;
    const model = models.find((m) => m.id === modelId);
    return model ? modelKindLabel(model.kind) : "USB TTL 串口";
  };

  const reset = () => {
    setModel(DEFAULT_ROBOT_MODEL);
    setQuery("");
    setOpen(false);
  };

  const handlePickExisting = (name: string) => {
    onSelect(name);
    reset();
  };

  const handleCreate = async () => {
    if (!canCreate) return;
    const ok = await onCreateNew(trimmed, model);
    if (ok) reset();
  };

  return (
    <>
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          role="combobox"
          aria-expanded={open}
          disabled={isLoading}
          className="w-full justify-between min-[1800px]:px-2 min-[1800px]:gap-1 bg-sky-50 border-sky-300 text-slate-900 hover:bg-sky-200 hover:text-slate-900 font-normal"
        >
          <span className={cn("truncate", selectedName ? "" : "text-slate-600")}>
            {isLoading ? (
              "加载中…"
            ) : selectedName ? (
              <>
                {selectedName}
                <span className="ml-1.5 text-xs opacity-70">{robotKindLabel(selectedName)}</span>
              </>
            ) : (
              "选择机器人 Select robot"
            )}
          </span>
          <ChevronsUpDown className="ml-2 min-[1800px]:ml-0 h-4 w-4 shrink-0 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        className="p-0 bg-sky-50 border-sky-300 text-slate-900"
        style={{ width: "min(92vw,max(300px,var(--radix-popover-trigger-width)))" }}
        align="start"
      >
        <Command className="bg-sky-50">
          <CommandInput
            placeholder="搜索或输入新名称…"
            value={query}
            onValueChange={setQuery}
            onKeyDown={(e) => {
              if (e.key === "Enter" && canCreate) {
                e.preventDefault(); e.stopPropagation();
                handleCreate();
              }
            }}
            className="text-slate-900"
          />
          <CommandList>
            {availableNames.length === 0 && (
              <CommandEmpty className="py-4 text-sm text-slate-600 text-center">
                暂无机器人，输入名称即可创建。
              </CommandEmpty>
            )}
            {availableNames.length > 0 && (
              <CommandGroup heading="已有机器人 Existing">
                {availableNames.map((name) => (
                  <CommandItem
                    key={name}
                    value={name}
                    onSelect={() => handlePickExisting(name)}
                    className="text-slate-900 aria-selected:bg-sky-200"
                  >
                    <Check
                      className={cn(
                        "mr-2 h-4 w-4",
                        selectedName === name ? "opacity-100" : "opacity-0"
                      )}
                    />
                    <span className="flex-1 truncate">{name}</span>
                    <span className="ml-2 shrink-0 text-xs opacity-70">{robotKindLabel(name)}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            )}
          </CommandList>
          <label className="flex items-center gap-2 px-3 py-2 text-sm text-slate-800 border-t border-sky-200">
            新建机型
            <select aria-label="新建机型" className="rounded-md border border-sky-300 bg-sky-50 p-2 flex-1" value={model}
              onKeyDown={e=>e.stopPropagation()} onChange={e=>setModel(e.target.value)}>
              {models.map((m) => (
                <option key={m.id} value={m.id}>{modelOptionLabel(m)}</option>
              ))}
            </select>
          </label>
          <button
            type="button"
            onClick={handleCreate}
            disabled={createDisabled}
            className="flex w-full items-center gap-2 border-t border-sky-300 px-3 py-2 text-sm text-slate-900 hover:bg-sky-200 disabled:cursor-not-allowed disabled:text-slate-600 disabled:hover:bg-transparent"
          >
            <Plus className="h-4 w-4" />
            {createLabel}
          </button>
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              setModelImportOpen(true);
            }}
            className="flex w-full items-center gap-2 border-t border-sky-200 px-3 py-2 text-sm text-blue-700 hover:bg-sky-200"
          >
            <Plus className="h-4 w-4" />
            新建机械臂型号…
          </button>
        </Command>
      </PopoverContent>
    </Popover>
    <RobotModelImportDialog
      open={modelImportOpen}
      onOpenChange={setModelImportOpen}
      onImported={async (m) => {
        await refreshModels();
        setModel(m.id);
      }}
    />
    </>
  );
};

export default RobotSelector;
