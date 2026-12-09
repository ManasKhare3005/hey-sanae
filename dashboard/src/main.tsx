import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/m-plus-rounded-1c/latin-400.css";
import "@fontsource/m-plus-rounded-1c/latin-500.css";
import "@fontsource/m-plus-rounded-1c/latin-700.css";
import "@fontsource/m-plus-rounded-1c/latin-800.css";
import "@fontsource/jetbrains-mono/400.css";
import "@fontsource/jetbrains-mono/500.css";
import App from "./App";
import PairScreen from "./components/PairScreen";
import { setRemote } from "./remote";
import "./styles.css";

/** On another device (the old laptop) the page needs a key first: no key -> the pairing screen. */
async function start() {
  let paired = true;
  try {
    const ping = await fetch("/api/ping").then((r) => r.json());
    setRemote(!ping.local);
    if (!ping.local) paired = (await fetch("/api/state")).status !== 401;
  } catch {
    /* offline: the app shows its own banner */
  }
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      {paired ? <App /> : <PairScreen />}
    </StrictMode>,
  );
}
void start();
