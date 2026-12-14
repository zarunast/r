const placeholder = "+7 (___) ___-__-__";

function localDigits(value: string) {
  const digits = value.replace(/\D/g, "");
  const hasPrefix = value.startsWith("+7") ||
    (digits.length === 11 && /^[78]/.test(digits)) ||
    /^[78]$/.test(value);
  return hasPrefix ? digits.slice(1) : digits;
}

function formatPhone(digits: string) {
  if (!digits) return "";
  return "+7 (" + digits.slice(0, 3) +
    (digits.length > 3 ? ") " + digits.slice(3, 6) : "") +
    (digits.length > 6 ? "-" + digits.slice(6, 8) : "") +
    (digits.length > 8 ? "-" + digits.slice(8, 10) : "");
}

function applyMask(field: HTMLInputElement) {
  const value = field.value;
  const beforeCaret = value.slice(0, field.selectionStart ?? value.length);
  const position = localDigits(beforeCaret).length;
  const digits = localDigits(value).slice(0, 10);
  const formatted = formatPhone(digits) || (/^(?:\+7|7|8)$/.test(value) ? "+7" : "");
  field.value = formatted;
  field.setCustomValidity(formatted && digits.length !== 10 ? "Введите номер телефона полностью." : "");
  if (beforeCaret.length === value.length) {
    field.setSelectionRange(formatted.length, formatted.length);
  } else {
    let count = 0;
    let caret = Math.min(4, formatted.length);
    while (caret < formatted.length && count < position) {
      if (/\d/.test(formatted[caret])) count++;
      caret++;
    }
    field.setSelectionRange(caret, caret);
  }
}

export function PhoneInput({
  name,
  defaultValue = "",
  required = false,
}: {
  name: string;
  defaultValue?: string;
  required?: boolean;
}) {
  const existing = localDigits(defaultValue);
  return (
    <input
      name={name}
      type="tel"
      autoComplete="tel"
      inputMode="tel"
      placeholder={placeholder}
      defaultValue={existing.length === 10 ? formatPhone(existing) : defaultValue}
      required={required}
      onChange={(event) => applyMask(event.currentTarget)}
      onKeyDown={(event) => {
        if (event.key !== "Backspace" && event.key !== "Delete") return;
        const field = event.currentTarget;
        const position = field.selectionStart;
        if (position === null || position !== field.selectionEnd || position < 4) return;
        const step = event.key === "Backspace" ? -1 : 1;
        let index = position + (step < 0 ? -1 : 0);
        const value = field.value;
        if (/\d/.test(value.charAt(index))) return;
        while (index >= 4 && index < value.length && !/\d/.test(value[index])) index += step;
        if (index < 4 || index >= value.length) return;
        event.preventDefault();
        field.setRangeText("", index, index + 1, "start");
        applyMask(field);
      }}
    />
  );
}
