import { useMutation } from "@tanstack/react-query";

import { api } from "@/api/client";

/** No query cache -- each generation is a one-off action (click "Generate",
 * get a draft), never something to refetch or key by description. */
export function useGenerateDag() {
  return useMutation({
    mutationFn: async (description: string) => {
      const { data, error } = await api.POST("/api/ai/generate-dag", {
        body: { description },
      });
      if (error) throw error;
      return data.dag_definition;
    },
  });
}
