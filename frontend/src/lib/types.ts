export interface ChatMessage {
  id: string | null;
  role: "user" | "assistant";
  content: string;
}

export interface PendingToolCall {
  id: string;
  name: string;
  args: Record<string, unknown>;
}

export interface PendingApproval {
  interrupt_id: string;
  checkpoint_id: string;
  calls: PendingToolCall[];
}

export interface ChatResponse {
  thread_id: string;

  status:
    | "ready"
    | "awaiting_approval"
    | "incomplete";

  messages: ChatMessage[];

  approval: PendingApproval | null;
}

export interface ProgressEvent {
  stage: string;
  status: string;

  tool?: string;
  completed?: number;
  total?: number;
}

export type ProgressNotice =
  | {
      type: "started";
      data: { thread_id: string };
    }
  | {
      type: "progress";
      data: ProgressEvent;
    };