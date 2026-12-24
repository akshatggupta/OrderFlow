import { useActivity } from "../data";
import { Orders } from "./Orders.tsx";
import { Empty, Panel } from "./Panel.tsx";

export function Signals() {
  const { signals } = useActivity();
  return (
    <Panel title="Signals" area="signals">
      {signals.length === 0 ? (
        <Empty>
          No signals yet. The strategy waits until one side clearly outweighs the other.
        </Empty>
      ) : (
        <Orders label="Latest signals" orders={signals} />
      )}
    </Panel>
  );
}
