function QuickReplies({ replies, onSelect, disabled }) {
  if (!replies?.length) return null;
  return (
    <div className="quick-replies">
      {replies.map((reply) => (
        <button
          type="button"
          key={reply}
          disabled={disabled}
          onClick={() =>
            onSelect({ type: "button", action: "quick_reply", value: reply })
          }
        >
          {reply}
        </button>
      ))}
    </div>
  );
}
export default QuickReplies;
