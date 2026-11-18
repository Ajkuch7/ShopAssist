import { useEffect, useRef } from "react";
import MessageBubble from "./MessageBubble.jsx";
import OrderCards from "./OrderCards.jsx";
import ProductCard from "./ProductCard.jsx";
import SummaryCard from "./SummaryCard.jsx";
function MessageList({ messages, typing, onSelect }) {
  const endRef = useRef(null);
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, typing]);
  const lastOrdersIndex = messages.reduce(
    (last, message, index) => (message.orders?.length ? index : last),
    -1,
  );
  return (
    <div className="message-list">
      {messages.map((message, index) => (
        <div key={`${message.timestamp.toISOString()}-${index}`}>
          <MessageBubble message={message} />
          {message.orders?.length > 0 && (
            <OrderCards
              orders={message.orders}
              onSelect={onSelect}
              disabled={index !== lastOrdersIndex}
            />
          )}
          {message.products?.length > 0 && (
            <div className="recommendations">
              {message.products.map((product, productIndex) => (
                <ProductCard
                  key={product.product_id || productIndex}
                  product={product}
                  index={productIndex}
                  onSelect={onSelect}
                />
              ))}
            </div>
          )}
          <SummaryCard summary={message.summaryCard} />
        </div>
      ))}
      {typing && (
        <div className="typing">
          <span />
          <span />
          <span />
          ShopAssist is typing...
        </div>
      )}
      <div ref={endRef} />
    </div>
  );
}
export default MessageList;
