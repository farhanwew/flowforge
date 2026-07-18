import { ChevronLeft, ChevronRight } from "lucide-react";

import { Button } from "@/components/ui/button";

interface CursorPaginationProps {
  hasPrevious: boolean;
  hasNext: boolean;
  onPrevious: () => void;
  onNext: () => void;
}

// Previous/Next only -- the backend is keyset (cursor) pagination, not
// offset, so there's no cheap way to jump to an arbitrary page number the
// way shadcn's numbered <Pagination> demo does. See useCursorPagination.ts.
export function CursorPagination({ hasPrevious, hasNext, onPrevious, onNext }: CursorPaginationProps) {
  return (
    <div className="flex items-center justify-end gap-2">
      <Button variant="outline" size="sm" disabled={!hasPrevious} onClick={onPrevious}>
        <ChevronLeft className="size-4" />
        Previous
      </Button>
      <Button variant="outline" size="sm" disabled={!hasNext} onClick={onNext}>
        Next
        <ChevronRight className="size-4" />
      </Button>
    </div>
  );
}
