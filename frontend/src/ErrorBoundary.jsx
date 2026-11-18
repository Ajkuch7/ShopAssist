import React from "react";

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error) {
    return { error };
  }
  componentDidCatch(error, info) {
    console.error("Application error", error, info);
  }
  render() {
    return this.state.error ? (
      <main className="page-state error-state">
        ShopAssist encountered an unexpected error. Please refresh the page.
      </main>
    ) : (
      this.props.children
    );
  }
}
