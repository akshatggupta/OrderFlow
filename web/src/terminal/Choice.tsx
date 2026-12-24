import type { ReactNode } from "react";

interface Props<T extends string> {
  /** Read by screen readers, and the name of the radio group. */
  label: string;
  options: readonly T[];
  value: T;
  onChange: (value: T) => void;
  className: string | undefined;
  children: (option: T) => ReactNode;
}

/** One of a few. Built on radio buttons, so the arrow keys work. */
export function Choice<T extends string>({
  label,
  options,
  value,
  onChange,
  className,
  children,
}: Props<T>) {
  return (
    <div className={className} role="radiogroup" aria-label={label}>
      {options.map((option) => (
        <label key={option} data-chosen={option === value || undefined}>
          <input
            type="radio"
            className="hidden"
            name={label}
            value={option}
            checked={option === value}
            onChange={() => onChange(option)}
          />
          {children(option)}
        </label>
      ))}
    </div>
  );
}
