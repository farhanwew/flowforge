import { Link, Outlet, useLocation } from "react-router-dom";
import { useMemo } from "react";
import { Activity, History, LayoutList, LogOut, Users } from "lucide-react";

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar";
import { useAuth } from "@/lib/auth-context";

export function AppShell() {
  const location = useLocation();
  const { email, tenantId, logout, role } = useAuth();

  const navItems = useMemo(
    () => [
      { to: "/", label: "Workflows", icon: LayoutList },
      { to: "/history", label: "Run history", icon: History },
      { to: "/health", label: "Health", icon: Activity },
      ...(role === "admin" ? [{ to: "/users" as const, label: "Users", icon: Users }] : []),
    ],
    [role],
  );

  return (
    <SidebarProvider>
      <Sidebar>
        <SidebarHeader className="px-3 py-2 text-sm font-semibold">FlowForge</SidebarHeader>
        <SidebarContent>
          <SidebarGroup>
            <SidebarGroupContent>
              <SidebarMenu>
                {navItems.map((item) => (
                  <SidebarMenuItem key={item.to}>
                    <SidebarMenuButton
                      render={<Link to={item.to} />}
                      isActive={location.pathname === item.to}
                    >
                      <item.icon />
                      <span>{item.label}</span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        </SidebarContent>
        <SidebarFooter className="gap-1 px-3 py-2 text-xs text-muted-foreground">
          <div className="truncate">{email}</div>
          <div className="truncate opacity-60">{tenantId}</div>
          <button
            onClick={logout}
            className="mt-1 flex items-center gap-1 text-left hover:text-foreground"
          >
            <LogOut className="size-3" /> Log out
          </button>
        </SidebarFooter>
      </Sidebar>
      <SidebarInset>
        <header className="flex items-center gap-2 border-b px-4 py-2">
          <SidebarTrigger />
        </header>
        <main className="flex-1 overflow-auto p-6">
          <Outlet />
        </main>
      </SidebarInset>
    </SidebarProvider>
  );
}
