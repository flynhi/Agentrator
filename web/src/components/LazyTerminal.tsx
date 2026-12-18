import { Suspense, lazy, type ComponentProps } from "react";

// xterm.js is large; load it only when a terminal is shown.
const Inner = lazy(() => import("./LiveTerminal").then((m) => ({ default: m.LiveTerminal })));

export function LiveTerminal(props: ComponentProps<typeof Inner>) {
  return (
    <Suspense fallback={<div className={props.className} />}>
      <Inner {...props} />
    </Suspense>
  );
}
