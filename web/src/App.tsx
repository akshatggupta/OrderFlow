import { useEffect } from "react";

import { Bar } from "./bar/Bar.tsx";
import { Footer } from "./Footer.tsx";
import { Hero } from "./hero/Hero.tsx";
import { Journey } from "./story/Journey.tsx";
import { Services } from "./story/Services.tsx";
import { Terminal } from "./terminal/Terminal.tsx";

export function App() {
  // The browser looks for the target of a link such as /#terminal before React has made it.
  useEffect(() => {
    const target = document.getElementById(location.hash.slice(1));
    target?.scrollIntoView();
  }, []);

  return (
    <>
      <Bar />
      <main>
        <Hero />
        <Journey />
        <Services />
        <Terminal />
      </main>
      <Footer />
    </>
  );
}
