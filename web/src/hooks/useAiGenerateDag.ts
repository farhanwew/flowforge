import { useMutation } from "@tanstack/react-query";

import { api } from "@/api/client";

export interface GenerateDagResult {
  dag_definition: Record<string, unknown>;
  reasoning?: string | null;
}

export function useGenerateDag() {
  return useMutation({
    mutationFn: async ({
      description,
      reasoning,
    }: {
      description: string;
      reasoning?: string;
    }): Promise<GenerateDagResult> => {
      const { data, error } = await api.POST("/api/ai/generate-dag", {
        body: { description, reasoning: reasoning ?? null },
      });
      if (error) throw error;
      return data as GenerateDagResult;
    },
  });
}
