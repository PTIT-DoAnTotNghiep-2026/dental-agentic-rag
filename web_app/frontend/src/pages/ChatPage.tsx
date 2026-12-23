import { navigate } from "../lib/router";
import { PlusIcon } from "../components/icons";
import { useChat } from "../features/chat/context";
import { Conversation, Samples } from "../features/chat/Thread";
import { Composer } from "../features/chat/Composer";
import { TopicsPanel } from "../features/chat/TopicsPanel";
import { PageHeader, SystemStatus } from "../features/shell/AppShell";

/** Màn hình hỏi đáp (nằm trong AppShell và ChatProvider). */
export function ChatPage() {
  const { conversationId, conversations, messages } = useChat();
  const welcome = !conversationId && messages.length === 0;
  const title = conversationId
    ? conversations.find((c) => c.id === conversationId)?.title ?? "Cuộc trò chuyện"
    : "Trợ lý nha khoa";

  return (
    <>
      <PageHeader
        title={title}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <SystemStatus />
            <span className="rounded-md bg-accent/10 px-2 py-0.5 text-[11.5px] font-medium text-accent">
              Trợ lý AI tham khảo
            </span>
          </span>
        }
        actions={
          !welcome && (
            <button className="btn-quiet" onClick={() => navigate("/")}>
              <PlusIcon size={18} />
              <span className="hidden sm:inline">Hỏi câu mới</span>
            </button>
          )
        }
      />
      <div className="flex min-h-0 flex-1 gap-4 px-2 pb-2 md:px-6 md:pb-6 short:md:pb-3">
        <section className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-3xl bg-surface/55 shadow-[inset_0_0_0_1px_rgb(var(--hl)/var(--hl-a)),0_10px_30px_-18px_rgb(var(--shade)/0.35)]">
          <Conversation />
          {welcome && <Samples />}
          <Composer />
        </section>
        <TopicsPanel />
      </div>
    </>
  );
}
