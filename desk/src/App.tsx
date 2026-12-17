import { Classic } from "./Classic";
import { Desk } from "./Desk";
import { useHealth } from "./Start";

export default function App() {
  const health = useHealth();
  return health?.planner === "classic" ? <Classic health={health} /> : <Desk health={health} />;
}
