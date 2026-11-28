import { useState } from "react";
import AgentActivity from "./AgentActivity.jsx";
import CustomerPicker from "./CustomerPicker.jsx";
import MessageList from "./MessageList.jsx";
import ProductCard from "./ProductCard.jsx";
import QuickReplies from "./QuickReplies.jsx";
import SummaryCard from "./SummaryCard.jsx";

function ChatWidget({
  close,
  messages,
  orders,
  products,
  summaryCard,
  quickReplies,
  toolsUsed,
  typing,
  ended,
  error,
  customers,
  customerId,
  onCustomerChange,
  onSubmit,
  onNewChat,
  focus,
  onClearFocus,
}) {
  const [draft, setDraft] = useState("");
  const submit = (event) => {
    event?.preventDefault();
    onSubmit(draft);
    setDraft("");
  };
  return (
    <aside className="chat-panel">
      <header className="chat-header">
        <div className="chat-title">
          <div className="support-avatar">✦</div>
          <div>
            <h2>ShopAssist Support</h2>
            <span>
              <i />
              Online · synthetic demo
            </span>
          </div>
        </div>
        <div className="chat-actions">
          <button
            onClick={onNewChat}
            title="Start a new chat"
            aria-label="Start a new chat"
          >
            ↻
          </button>
          <button
            onClick={close}
            title="Close support"
            aria-label="Close support"
          >
            ×
          </button>
        </div>
      </header>
      <div className="chat-controls">
        <CustomerPicker
          customers={customers}
          value={customerId}
          onChange={onCustomerChange}
        />
      </div>
      {focus?.order_id && (
        <div className="focus-chip">
          {focus.name || "Order"}, Order #{focus.order_id}
          <button
            type="button"
            onClick={onClearFocus}
            aria-label="Clear product focus"
          >
            ×
          </button>
        </div>
      )}
      <MessageList messages={messages} typing={typing} onSelect={onSubmit} />
      {error && <div className="error-state">{error}</div>}
      <AgentActivity tools={toolsUsed} />
      <QuickReplies
        replies={quickReplies}
        onSelect={onSubmit}
        disabled={typing || ended}
      />
      {ended ? (
        <button type="button" className="start-chat-ended" onClick={onNewChat}>
          Start new chat
        </button>
      ) : (
        <form className="composer" onSubmit={submit}>
          <input
            disabled={typing}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Type a message..."
            aria-label="Message ShopAssist"
          />
          <button disabled={typing || !draft.trim()} aria-label="Send message">
            ↑
          </button>
        </form>
      )}
    </aside>
  );
}
export default ChatWidget;
