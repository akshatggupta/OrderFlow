import { useActivity } from "../data";
import { Orders } from "./Orders.tsx";
import { Empty, Panel } from "./Panel.tsx";

export function Fills() {
  const { fills } = useActivity();
  return (
    <Panel title="Paper fills" area="fills">
      {fills.length === 0 ? (
        <Empty>No fills yet. A signal becomes a fill at the next price from the exchange.</Empty>
      ) : (
        <Orders label="Latest paper fills" orders={fills} />
      )}
    </Panel>
  );
}
