import { useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";
import { queryKeys } from "@/lib/query-keys";

export function useHealthSummary() {
  return useQuery({
    queryKey: queryKeys.healthSummary(),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/runs/health/summary", {});
      if (error) throw error;
      return data;
    },
    // Health panel is a monitoring surface, not a one-shot read -- keep it
    // fresh without the user needing to manually refresh the page.
    refetchInterval: 30_000,
  });
}
