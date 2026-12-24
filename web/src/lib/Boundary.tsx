import { Component, type ReactNode } from "react";

interface Props {
  /** Shown instead of the children after one of them failed. */
  fallback: ReactNode;
  onError?: () => void;
  children: ReactNode;
}

/** Keeps the rest of the page alive when one part of it fails. */
export class Boundary extends Component<Props, { failed: boolean }> {
  override state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  override componentDidCatch(): void {
    this.props.onError?.();
  }

  override render(): ReactNode {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}
