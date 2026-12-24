declare const React: any;

const STATES: any = {
  live: ["On sale", { now: Date.parse(EDITION.startsAt) + 864e5 * 3 }],
  resale: ["Resale switched on", { now: Date.parse(EDITION.startsAt) + 864e5 * 3, resale: true }],
  soon: ["Before launch", { now: Date.parse(EDITION.startsAt) - 864e5 }],
  ended: ["After it ends", { now: Date.parse(EDITION.endsAt) + 1 }],
};
function Review() {
  const [s, setS] = useState("live");
  Object.assign(PREVIEW, { on: true, resale: undefined }, STATES[s][1]);
  return (
    <>
      <div className="rv">
        <p>Draft for review. Sample lineup, price and dates. Checkout is off.</p>
        <label>
          Show
          <select id="state" value={s} onChange={(e: any) => setS(e.target.value)}>
            {Object.keys(STATES).map((k) => (
              <option key={k} value={k}>{STATES[k][0]}</option>
            ))}
          </select>
        </label>
      </div>
      <header className="sb"><img src="assets/xsolla-mall-logo.svg" alt="Xsolla Mall" width="108" height="40" /></header>
      <MonthlyBundlePage />
      <footer className="sb">Header and footer come from Shop Builder. They are placeholders here.</footer>
    </>
  );
}
(window as any).ReactDOM.createRoot(document.getElementById("root")).render(<Review />);
