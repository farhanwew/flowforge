import { Badge } from "@/components/ui/badge";
import { runStatusStyle } from "@/lib/status";

export function StatusBadge({ status }: { status: string }) {
  const style = runStatusStyle(status);
  return <Badge className={style.badgeClass}>{style.label}</Badge>;
}
