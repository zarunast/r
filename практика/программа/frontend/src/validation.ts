const fieldNames: Record<string, string> = {
  number: "Номер абитуриента",
  applicant_number: "Номер абитуриента",
  surname: "Фамилия",
  first_name: "Имя",
  patronymic: "Отчество",
  direction: "Направление",
  certificate_average: "Средний балл аттестата",
  username: "Логин",
  password: "Пароль",
  priority: "Приоритет",
  quota: "Категория конкурса",
  seats: "Количество мест",
  enrolled_at: "Дата зачисления",
  order_number: "Номер приказа",
  order_date: "Дата приказа",
  protocol_number: "Номер протокола",
  protocol_date: "Дата протокола",
  comment: "Комментарий",
  year: "Год кампании",
  file: "Файл",
};

const apiMessages: Record<string, string> = {
  missing: "Обязательное поле",
  string_pattern_mismatch: "Недопустимый формат",
  string_too_short: "Значение слишком короткое",
  string_too_long: "Значение слишком длинное",
  int_parsing: "Введите целое число",
  int_type: "Введите целое число",
  date_from_datetime_parsing: "Укажите корректную дату",
  date_parsing: "Укажите корректную дату",
  literal_error: "Выберите допустимое значение",
  greater_than_equal: "Значение ниже допустимого",
  less_than_equal: "Значение выше допустимого",
};

export function describeValidationError(issue: {
  loc?: Array<string | number>;
  type?: string;
}) {
  const name = issue.loc?.at(-1);
  const title = typeof name === "string" ? fieldNames[name] : undefined;
  const message =
    (issue.type && apiMessages[issue.type]) || "Некорректное значение";
  return title ? `${title} — ${message}` : message;
}

export function localizeFormErrors() {
  const validate = (event: Event) => {
    const input = event.target;
    if (
      !(
        input instanceof HTMLInputElement ||
        input instanceof HTMLSelectElement ||
        input instanceof HTMLTextAreaElement
      )
    )
      return;
    if (event.type !== "invalid") {
      input.setCustomValidity("");
      return;
    }
    const state = input.validity;
    if (state.customError) return;
    let message = "Проверьте значение в этом поле.";
    if (state.valueMissing) message = "Заполните это обязательное поле.";
    else if (state.badInput) message = "Введите значение в допустимом формате.";
    else if (state.typeMismatch)
      message = "Проверьте формат введённого значения.";
    else if (state.patternMismatch) message = "Используйте допустимые символы.";
    else if (state.rangeOverflow || state.rangeUnderflow) {
      const min = input.getAttribute("min");
      const max = input.getAttribute("max");
      if (min && max) message = `Введите значение от ${min} до ${max}.`;
      else if (min) message = `Введите значение не меньше ${min}.`;
      else if (max) message = `Введите значение не больше ${max}.`;
    } else if (state.stepMismatch) message = "Проверьте точность числа.";
    input.setCustomValidity(message);
  };
  document.addEventListener("invalid", validate, true);
  document.addEventListener("input", validate, true);
  document.addEventListener("change", validate, true);
}
