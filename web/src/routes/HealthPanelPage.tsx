import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { useHealthSummary } from "@/hooks/useHealthSummary";

function StatTile({ label, value }: { label: string; value: string }) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-normal text-muted-foreground">{label}</CardTitle>
      </CardHeader>
      <CardContent className="text-2xl font-semibold">{value}</CardContent>
    </Card>
  );
}

export function HealthPanelPage() {
  const { data, isLoading, isError, error } = useHealthSummary();

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">24h health</h1>

      {isLoading && <Skeleton className="h-32 w-full" />}
      {isError && <ErrorState message={errorMessage(error)} />}

      {data && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <StatTile label="Active runs" value={String(data.active_runs)} />
          <StatTile
            label="Success rate (24h)"
            value={
              data.success_rate_24h === null ? "--" : `${Math.round(data.success_rate_24h * 100)}%`
            }
          />
          <StatTile label="Succeeded (24h)" value={String(data.succeeded_24h)} />
          <StatTile label="Failed (24h)" value={String(data.failed_24h)} />
          <StatTile
            label="Avg duration (24h)"
            value={
              data.avg_duration_seconds_24h === null
                ? "--"
                : `${Math.round(data.avg_duration_seconds_24h)}s`
            }
          />
        </div>
      )}
    </div>
  );
}
