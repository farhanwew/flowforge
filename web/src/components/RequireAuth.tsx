import { Navigate, useLocation } from "react-router-dom";

import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth-context";

export function RequireAuth({ children }: { children: React.ReactNode }) {
  const { isAuthenticated, isBootstrapping } = useAuth();
  const location = useLocation();

  // Wait for the silent-refresh-on-load attempt to resolve before deciding
  // -- accessToken starts null on every hard refresh (it's never persisted),
  // so checking isAuthenticated before that resolves flash-redirected an
  // already-logged-in user to /login and back the instant the refresh
  // landed a moment later. See auth-context.tsx's isBootstrapping doc.
  if (isBootstrapping) {
    return <Skeleton className="h-40 w-full" />;
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }
  return <>{children}</>;
}
