import React from "react";
import ReactDOM from "react-dom/client";
import StoreApp from "./StoreApp.jsx";
import ErrorBoundary from "./ErrorBoundary.jsx";
import "./styles.css";

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <ErrorBoundary>
      <StoreApp />
    </ErrorBoundary>
  </React.StrictMode>,
);
