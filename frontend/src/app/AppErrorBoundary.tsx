import { Component } from "react";
import type { ErrorInfo, ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

export default class AppErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Twiggy UI render failure", error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return <main className="app-fatal-error" role="alert"><section><p className="eyebrow">TWIGGY NEEDS A MOMENT</p><h1>This screen could not be displayed</h1><p>{this.state.error.message || "An unexpected rendering error occurred."}</p><button type="button" className="button button-primary" onClick={() => window.location.reload()}>Reload this screen</button></section></main>;
    }
    return this.props.children;
  }
}
