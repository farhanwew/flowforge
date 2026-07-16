// Shared error/loading convention (Prompts/06-realtime-dashboard.md): every
// view gates on TanStack Query's isLoading/isError with this pair rather
// than a hand-rolled per-view spinner or error message.

export function ErrorState({ message }: { message: string }) {
  return (
    <div className="rounded-md border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
      {message}
    </div>
  );
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message;
  if (typeof error === "object" && error !== null && "detail" in error) {
    return String((error as { detail: unknown }).detail);
  }
  return "Something went wrong.";
}
