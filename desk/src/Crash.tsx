import { Component, type ReactNode } from "react";
import { KEPT } from "./Desk";
import { Alert, OUTLINE, Panel, SOLID } from "./ui";

interface Props {
  children: ReactNode;
  reload?: () => void; // the tests give their own: jsdom cannot load a page
}

/** The page when a part of it breaks: without this, React removes everything and the screen is empty.
 *  A class, because React has no hook for it:
 *  https://react.dev/reference/react/Component#catching-rendering-errors-with-an-error-boundary */
export class Crash extends Component<Props, { broken: boolean }> {
  state = { broken: false };
  static getDerivedStateFromError = () => ({ broken: true });

  render() {
    const { children, reload = () => location.reload() } = this.props;
    if (!this.state.broken) return children;
    return (
      <Panel>
        <div className="space-y-part">
          <Alert title="This page stopped working">
            Your trips are still there. Load the page again. If it stops again, start a new trip.
          </Alert>
          <button type="button" className={`${SOLID} w-full`} onClick={reload}>
            Load the page again
          </button>
          <button
            type="button"
            className={`${OUTLINE} w-full`}
            onClick={() => {
              sessionStorage.removeItem(KEPT); // the trip that breaks the page does not open again
              reload();
            }}
          >
            Start a new trip
          </button>
        </div>
      </Panel>
    );
  }
}
