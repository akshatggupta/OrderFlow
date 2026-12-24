import type { CSSProperties } from "react";

import type { Side } from "../data";
import styles from "./hero.module.css";

/** Widths in the display style, in em. They let the price fill the screen whatever its length. */
const DIGIT = 0.72;
const PUNCTUATION = 0.31;

const isDigit = (character: string) => character >= "0" && character <= "9";

interface Props {
  /** Null until the first price arrives: flat strokes stand in for the digits. */
  text: string | null;
  side: Side | undefined;
}

/** A price set as large as the screen allows. Only the digits that changed flash in the colour of the trade. */
export function PriceDigits({ text, side }: Props) {
  const characters = [...(text ?? "00,000.0")];
  const width = characters.reduce(
    (sum, character) => sum + (isDigit(character) ? DIGIT : PUNCTUATION),
    0,
  );
  return (
    <p
      className={`${styles.digits} number`}
      style={{ "--em": width } as CSSProperties}
      data-empty={text === null || undefined}
    >
      <span className="hidden">{text ?? "No price yet"}</span>
      {characters.map((character, i) => (
        <span
          // A new key restarts the flash, so an unchanged digit stays calm.
          key={`${characters.length - i}${character}`}
          aria-hidden="true"
          data-character={character}
          data-side={side}
          data-digit={isDigit(character) || undefined}
        >
          {character}
        </span>
      ))}
    </p>
  );
}
