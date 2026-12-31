import WorkspaceGate from "@/components/WorkspaceGate";

export const instant = false;

export default function WorkspaceLayout({ children }: { children: React.ReactNode }) {
  return <WorkspaceGate>{children}</WorkspaceGate>;
}
