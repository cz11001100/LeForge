import { useQuery } from "@tanstack/react-query";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useApi } from "@/contexts/ApiContext";
import { listSimEnvironments } from "@/lib/jobsApi";

interface Props {
  value: string;
  onChange: (value: string) => void;
  expertOnly?: boolean;
  disabled?: boolean;
  compact?: boolean;
}

export default function BuiltinSimTaskSelect({ value, onChange, expertOnly, disabled, compact }: Props) {
  const { baseUrl, fetchWithHeaders } = useApi();
  const { data } = useQuery({
    queryKey: ["sim-environments", baseUrl],
    queryFn: ({ signal }) => listSimEnvironments(baseUrl, fetchWithHeaders, signal),
    staleTime: 30000,
  });
  const scene = data?.find((entry) => entry.kind === "builtin");
  const tabletopTasks = (expertOnly ? scene?.expert_tasks : scene?.tasks) ?? [
    "grasp the red ball", "grasp the blue ball",
  ];
  const binTasks = expertOnly ? [] : (data ?? []).filter((entry) => entry.robot_tasks).flatMap((entry) => entry.tasks ?? []);
  const tasks = [...tabletopTasks, ...binTasks];
  return (
    <Select value={value} onValueChange={onChange} disabled={disabled}>
      <SelectTrigger className={`bg-sky-50 border-sky-300 text-slate-900 ${compact ? "h-8 w-60" : ""}`}>
        <SelectValue>{value}</SelectValue>
      </SelectTrigger>
      <SelectContent className="bg-sky-100 border-sky-300 text-slate-900">
        {tasks.map((task) => <SelectItem key={task} value={task}>{task}</SelectItem>)}
      </SelectContent>
    </Select>
  );
}
