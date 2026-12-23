import { Component, type ReactNode } from "react";

/** One broken part shows a message where it was, instead of blanking the whole page.
 *  `at` says where you are; when it changes, the message clears. */
export default class Oops extends Component<{ at: string; children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidUpdate(before: { at: string }) {
    if (before.at !== this.props.at && this.state.error) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="panel" role="alert">
        <h3>This part of Trove stopped working</h3>
        <p className="muted">The rest still works. Loading the page again may help; if it keeps happening, please report it with the line below.</p>
        <p><code>{this.state.error.message.slice(0, 300)}</code></p>
        <button onClick={() => location.reload()}>Load again</button>
      </div>
    );
  }
}
