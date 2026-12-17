import {
  cloneElement,
  forwardRef,
  isValidElement,
  useId,
  type InputHTMLAttributes,
  type ReactElement,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react';
import { ChevronDown } from 'lucide-react';
import clsx from 'clsx';

export type ControlSize = 'sm' | 'md';

const CONTROL_SIZE: Record<ControlSize, string> = {
  sm: 'h-8 px-2.5 text-[13px]',
  md: 'h-9 px-3 text-[13px]',
};

/**
 * Class names for a text control, for the rare element that can't use Input,
 * Select or Textarea (a contentEditable, a third-party input).
 */
export function controlClasses({
  size = 'md',
  invalid = false,
  className,
}: { size?: ControlSize; invalid?: boolean; className?: string } = {}) {
  return clsx(
    'block w-full min-w-0 rounded-lg border bg-surface-2 text-fg placeholder:text-fg-muted/70 transition-colors',
    'focus:outline-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent',
    'disabled:cursor-not-allowed disabled:bg-surface-1 disabled:opacity-60',
    invalid ? 'border-danger focus:border-danger' : 'border-line-strong hover:border-fg-faint focus:border-fg-muted',
    CONTROL_SIZE[size],
    className,
  );
}

export interface FieldProps {
  /** Visible label. Leave it out only when the control has an aria-label. */
  label?: ReactNode;
  /** Keep the label for screen readers but don't draw it. */
  hideLabel?: boolean;
  /** One line under the control saying what to put in it. */
  help?: ReactNode;
  /** Shown in place of the help line, in the danger colour. */
  error?: ReactNode;
  required?: boolean;
  /** Applies to the wrapper. */
  className?: string;
  /** Explicit id for the control. One is made up otherwise. */
  id?: string;
  /** The control. Field passes it id, aria-describedby and aria-invalid. */
  children: ReactElement;
}

/**
 * Label, control, then a help or error line. Input, Select and Textarea use it,
 * so most code never needs it directly. Use it to label a custom control.
 *
 *   <Field label="Owner" help="Who gets the alert."><MyPicker /></Field>
 */
export function Field({ label, hideLabel, help, error, required, className, id, children }: FieldProps) {
  const autoId = useId();
  const controlId = id ?? autoId;
  const noteId = `${controlId}-note`;
  const note = error || help;
  const child = isValidElement<Record<string, unknown>>(children)
    ? cloneElement(children, {
        id: controlId,
        'aria-describedby': note ? noteId : undefined,
        'aria-invalid': error ? true : undefined,
      })
    : children;
  if (!label && !note) return child;
  return (
    <div className={clsx('flex min-w-0 flex-col gap-1.5', className)}>
      {label && <FieldLabel htmlFor={controlId} hidden={hideLabel} required={required}>{label}</FieldLabel>}
      {child}
      {note && <FieldNote id={noteId} error={!!error}>{note}</FieldNote>}
    </div>
  );
}

type FieldOwnProps = Omit<FieldProps, 'children' | 'className' | 'id'> & {
  /** Class for the wrapper (label, control, help). */
  className?: string;
  /** Class for the control itself. */
  controlClassName?: string;
  size?: ControlSize;
};

export type InputProps = FieldOwnProps & Omit<InputHTMLAttributes<HTMLInputElement>, 'size'>;

/**
 * Text input with an optional label, help line and error.
 * A disabled input keeps its title, so the reason it is off shows on hover.
 *
 *   <Input label="Name" value={name} onChange={(e) => setName(e.target.value)} error={err} />
 */
export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, hideLabel, help, error, required, className, controlClassName, size = 'md', id, title, ...rest },
  ref,
) {
  return (
    <Field label={label} hideLabel={hideLabel} help={help} error={error} required={required} className={className} id={id}>
      <input
        ref={ref}
        required={required}
        title={title}
        className={controlClasses({ size, invalid: !!error, className: controlClassName })}
        {...rest}
      />
    </Field>
  );
});

export interface SelectOption {
  value: string;
  label: ReactNode;
  disabled?: boolean;
}

export type SelectProps = FieldOwnProps &
  Omit<SelectHTMLAttributes<HTMLSelectElement>, 'size'> & {
    /** Options as data. Pass <option> children instead when you need groups. */
    options?: SelectOption[];
    /** A first, empty option ("Any", "Pick a column"). */
    placeholder?: string;
  };

/**
 * Native select in the design's look: a chevron, the control border and the
 * focus ring. Native keeps keyboard and mobile pickers working.
 *
 *   <Select label="Metric" value={m} onChange={(e) => setM(e.target.value)}
 *     options={[{ value: 'count', label: 'Case count' }]} />
 */
export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  { label, hideLabel, help, error, required, className, controlClassName, size = 'md', id, options, placeholder, children, title, ...rest },
  ref,
) {
  const autoId = useId();
  const controlId = id ?? autoId;
  const noteId = `${controlId}-note`;
  const note = error || help;
  if (import.meta.env.DEV && !label && !rest['aria-label'] && !rest['aria-labelledby']) {
    console.warn('[Select] needs a label or an aria-label.');
  }
  const bare = !label && !note;
  const control = (
    <span className={clsx('relative block min-w-0', bare && className)} title={title}>
      <select
        ref={ref}
        id={controlId}
        required={required}
        title={title}
        aria-describedby={note ? noteId : undefined}
        aria-invalid={error ? true : undefined}
        className={controlClasses({
          size,
          invalid: !!error,
          className: clsx('cursor-pointer appearance-none truncate pr-8', controlClassName),
        })}
        {...rest}
      >
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options?.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
        {children}
      </select>
      <ChevronDown
        aria-hidden
        size={15}
        className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-fg-muted"
      />
    </span>
  );
  if (bare) return control;
  return (
    <div className={clsx('flex min-w-0 flex-col gap-1.5', className)}>
      {label && <FieldLabel htmlFor={controlId} hidden={hideLabel} required={required}>{label}</FieldLabel>}
      {control}
      {note && <FieldNote id={noteId} error={!!error}>{note}</FieldNote>}
    </div>
  );
});

function FieldLabel({ htmlFor, hidden, required, children }: { htmlFor: string; hidden?: boolean; required?: boolean; children: ReactNode }) {
  return (
    <label htmlFor={htmlFor} className={clsx('text-[13px] font-medium text-fg-secondary', hidden && 'sr-only')}>
      {children}
      {required && (
        <span aria-hidden className="text-accent-strong">
          {' '}*
        </span>
      )}
    </label>
  );
}

function FieldNote({ id, error, children }: { id: string; error: boolean; children: ReactNode }) {
  return (
    <p id={id} className={clsx('m-0 text-[12px]', error ? 'text-danger' : 'text-fg-muted')}>
      {children}
    </p>
  );
}

export type TextareaProps = FieldOwnProps & TextareaHTMLAttributes<HTMLTextAreaElement>;

/** Multi-line text with the same label, help and error as Input. */
export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  { label, hideLabel, help, error, required, className, controlClassName, size = 'md', id, rows = 3, ...rest },
  ref,
) {
  return (
    <Field label={label} hideLabel={hideLabel} help={help} error={error} required={required} className={className} id={id}>
      <textarea
        ref={ref}
        rows={rows}
        required={required}
        className={controlClasses({
          size,
          invalid: !!error,
          className: clsx('h-auto py-2 leading-relaxed', controlClassName),
        })}
        {...rest}
      />
    </Field>
  );
});
