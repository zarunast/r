import { useState } from "react";
import {
  ArrowDownToLine,
  ArrowRight,
  BarChart3,
  FileChartColumn,
  FileJson2,
  FileSpreadsheet,
  Users,
} from "lucide-react";
import { jsonBody, useLoad, useStore } from "../store";
import {
  numberFormat,
  params,
  quotaLabels,
  statusLabels,
  type Group,
  type Statistics,
} from "../types";
import {
  Badge,
  Busy,
  Empty,
  ErrorState,
  Modal,
  PageHeading,
  SaveButton,
} from "../components/ui";
import { GroupPicker } from "../components/GroupPicker";
import { csvFile } from "./Rankings";

export function Reports() {
  const { year, demo, download, notify, api, refresh } = useStore();
  const { data, loading, error } = useLoad<Statistics>(
    `/reports/statistics?year=${year}`,
  );
  const [report, setReport] = useState<"ranking" | "1c" | null>(null);
  const [backingUp, setBackingUp] = useState(false);
  const [orderOpen, setOrderOpen] = useState(false);
  const groups = useLoad<Group[]>(`/catalog/groups?year=${year}`);
  const exportStats = () => {
    if (!data) return;
    csvFile(
      data.groups.map((g) => ({
        Направление: g.direction,
        Кампания: g.campaign,
        Форма: g.study_form,
        Категория: quotaLabels[g.quota],
        "Подано заявлений": g.applications,
        "В конкурсе": g.active,
        "План мест": g.seats ?? "Не задан",
      })),
      `Статистика приёма ${year}.csv`,
    );
    notify("Статистика приёма выгружена");
  };
  const cards = [
    {
      title: "Конкурсные списки",
      description: "Рейтинг по направлению и категории конкурса",
      icon: FileChartColumn,
      type: "Excel / PDF",
      action: () => setReport("ranking"),
      color: "blue",
    },
    {
      title: "Ведомость бухгалтерии",
      description:
        "Реестр договоров и сводка оплат по направлениям с общими итогами",
      icon: FileSpreadsheet,
      type: "Excel",
      action: async () => {
        try {
          await download(
            `/reports/accounting?year=${year}`,
            `Ведомость бухгалтерии ${year}.xlsx`,
          );
          notify("Ведомость выгружена");
        } catch (err) {
          notify((err as Error).message, "error");
        }
      },
      color: "green",
    },
    {
      title: "Приказ о зачислении",
      description:
        "Проект приказа и приложения по всем зачисленным СПО или по одному приказу",
      icon: FileSpreadsheet,
      type: "Word",
      action: () => setOrderOpen(true),
      color: "blue",
    },
    {
      title: "Пакет данных для 1С",
      description: "Данные после приказа о зачислении",
      icon: FileJson2,
      type: "JSON / XML",
      action: () => setReport("1c"),
      color: "violet",
    },
  ];
  return (
    <>
      <PageHeading
        title="Отчёты и статистика"
        subtitle={`Результаты приёмной кампании ${year} и выгрузки для подразделений`}
      >
        <button
          className="button"
          type="button"
          disabled={demo || backingUp}
          onClick={async () => {
            setBackingUp(true);
            try {
              const { filename } = await api<{ filename: string }>("/backups", {
                method: "POST",
              });
              refresh();
              notify(`Резервная копия создана: ${filename}`);
            } catch (failure) {
              notify((failure as Error).message, "error");
            } finally {
              setBackingUp(false);
            }
          }}
        >
          {backingUp ? "Создаём копию…" : "Создать резервную копию"}
        </button>
        <button
          className="button primary"
          onClick={exportStats}
          disabled={!data?.groups.length}
        >
          <ArrowDownToLine size={17} />
          Экспорт статистики
        </button>
      </PageHeading>
      <div className="report-cards">
        {cards.map(
          ({ title, description, icon: Icon, type, action, color }) => (
            <button className="report-card panel" key={title} onClick={action}>
              <div>
                <span className={`metric-icon icon-${color}`}>
                  <Icon size={23} />
                </span>
                <span className="file-type">{type}</span>
              </div>
              <h3>{title}</h3>
              <p>{description}</p>
              <span className="report-card-link">
                Сформировать отчёт
                <ArrowRight size={16} />
              </span>
            </button>
          ),
        )}
      </div>
      {error ? (
        <ErrorState error={error} />
      ) : loading ? (
        <Busy />
      ) : (
        data && (
          <>
            <div className="stats-overview">
              <div className="panel">
                <span className="overview-label">
                  <Users size={16} />
                  Абитуриентов
                </span>
                <strong>{numberFormat(data.applicants)}</strong>
                <small>Уникальных участников кампании</small>
              </div>
              <div className="panel">
                <span className="overview-label">
                  <FileSpreadsheet size={16} />
                  Подано заявлений
                </span>
                <strong>{numberFormat(data.applications)}</strong>
                <small>На все направления и формы обучения</small>
              </div>
              <div className="panel">
                <span className="overview-label">
                  <BarChart3 size={16} />
                  Зачислено
                </span>
                <strong>{numberFormat(data.statuses.enrolled || 0)}</strong>
                <small>По внесённым приказам о зачислении</small>
              </div>
            </div>
            <section
              className="panel"
              aria-label="Диаграмма распределения заявлений"
            >
              <div className="panel-heading">
                <h3>Заявления по статусам</h3>
              </div>
              <ul className="report-status-bars">
                {Object.entries(data.statuses).map(([status, count]) => (
                  <li key={status}>
                    <span>{statusLabels[status] ?? status}</span>
                    <meter
                      min={0}
                      max={Math.max(1, data.applications)}
                      value={count}
                      aria-label={statusLabels[status] ?? status}
                    />
                    <strong>{numberFormat(count)}</strong>
                  </li>
                ))}
              </ul>
            </section>
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Заполненность направлений</h2>
                  <p>
                    Количество действующих заявлений относительно плана мест
                  </p>
                </div>
                <Badge tone="blue" dot={false}>
                  {data.groups.length} конкурсных групп
                </Badge>
              </div>
              {!data.groups.length ? (
                <Empty
                  title="Нет данных для отчёта"
                  text="Загрузите заявления и задайте план приёма по направлениям."
                />
              ) : (
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Направление</th>
                        <th>Категория</th>
                        <th className="center">Подано</th>
                        <th className="center">Мест</th>
                        <th>Конкурс на место</th>
                        <th>Статус</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.groups.map((g, i) => (
                        <tr key={i}>
                          <td>
                            <div className="table-two-lines">
                              <strong>{g.direction}</strong>
                              <small>
                                {g.study_form} · {g.campaign}
                              </small>
                            </div>
                          </td>
                          <td>{quotaLabels[g.quota]}</td>
                          <td className="center">
                            {numberFormat(g.applications)}
                          </td>
                          <td className="center">{g.seats ?? "—"}</td>
                          <td>
                            <div className="competition-cell">
                              <span>
                                {g.seats
                                  ? (g.active / g.seats).toFixed(1)
                                  : "—"}
                              </span>
                              <span className="competition-track">
                                <i
                                  style={{
                                    width: `${g.seats ? Math.min(100, (g.active / g.seats) * 35) : 0}%`,
                                  }}
                                />
                              </span>
                            </div>
                          </td>
                          <td>
                            {g.overcrowded ? (
                              <Badge tone="amber">Выше плана</Badge>
                            ) : (
                              <Badge tone="gray" dot={false}>
                                {g.seats === null
                                  ? "Нет плана"
                                  : "В пределах плана"}
                              </Badge>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        )
      )}
      {demo && (
        <p className="page-footnote">
          В демо-режиме доступен CSV со статистикой. Excel, PDF и пакет для 1С
          формируются из рабочей базы после входа.
        </p>
      )}
      {orderOpen && (
        <EnrollmentOrderModal onClose={() => setOrderOpen(false)} />
      )}
      {report && (
        <ReportModal
          kind={report}
          groups={groups.data || []}
          onClose={() => setReport(null)}
        />
      )}
    </>
  );
}

function EnrollmentOrderModal({ onClose }: { onClose: () => void }) {
  const { year, demo, download, notify } = useStore();
  const orders = useLoad<string[]>(
    demo ? null : `/reports/enrollment-orders?year=${year}`,
  );
  const [allEnrolled, setAllEnrolled] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title="Проект приказа о зачислении" onClose={onClose}>
      {demo ? (
        <p>Войдите под учебной учётной записью для формирования приказа.</p>
      ) : orders.loading ? (
        <Busy />
      ) : orders.error ? (
        <ErrorState error={orders.error} />
      ) : (
        <form
          onSubmit={async (event) => {
            event.preventDefault();
            const fields = Object.fromEntries(
              new FormData(event.currentTarget),
            );
            setBusy(true);
            setError("");
            try {
              await download(
                "/reports/enrollment-order",
                "Приказ о зачислении.docx",
                jsonBody({ year, ...fields, all_enrolled: allEnrolled }),
              );
              notify("Проект приказа сформирован");
            } catch (failure) {
              setError((failure as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <div className="form-grid">
            <label className="field">
              Кого включить
              <select
                value={allEnrolled ? "all" : "registered"}
                onChange={(e) => setAllEnrolled(e.target.value === "all")}
              >
                <option value="all">Всех зачисленных СПО за год</option>
                <option value="registered" disabled={!orders.data?.length}>
                  По номеру зарегистрированного приказа
                </option>
              </select>
            </label>
            <label className="field">
              Номер приказа
              {allEnrolled ? (
                <input name="order_number" required maxLength={100} />
              ) : (
                <select name="order_number" required>
                  {orders.data?.map((number) => (
                    <option key={number}>{number}</option>
                  ))}
                </select>
              )}
            </label>
            <label className="field">
              Дата приказа
              <input name="order_date" type="date" required />
            </label>
            <label className="field">
              Номер протокола
              <input name="protocol_number" required maxLength={100} />
            </label>
            <label className="field">
              Дата протокола
              <input name="protocol_date" type="date" required />
            </label>
          </div>
          <p className="form-hint">
            В документ попадают абитуриенты со статусом «Зачислен» из выбранного
            списка.
          </p>
          {error && <ErrorState error={error} />}
          <div className="modal-footer">
            <SaveButton busy={busy} label="Скачать проект Word" />
          </div>
        </form>
      )}
    </Modal>
  );
}

function ReportModal({
  kind,
  groups,
  onClose,
}: {
  kind: "ranking" | "1c";
  groups: Group[];
  onClose: () => void;
}) {
  const { year, demo, download, notify } = useStore();
  const [index, setIndex] = useState(0);
  const [quota, setQuota] = useState("general");
  const [format, setFormat] = useState(kind === "ranking" ? "xlsx" : "json");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal
      title={
        kind === "ranking"
          ? "Выгрузка конкурсного списка"
          : "Пакет данных для 1С"
      }
      subtitle={`Приёмная кампания ${year}`}
      onClose={onClose}
    >
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          try {
            if (kind === "ranking")
              await download(
                format === "xlsx" ? `/reports/ranking-workbook?year=${year}`
                  : `/reports/ranking?${params({ year, ...groups[index], quota, format })}`,
                `Конкурсный список ${year}.${format}`,
              );
            else
              await download(
                `/exports/1c?year=${year}&format=${format}`,
                `enrolled-${year}.${format}`,
              );
            notify("Файл отчёта сформирован");
            onClose();
          } catch (err) {
            setError((err as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        {kind === "ranking" && format === "xlsx" && (
          <p className="notice-inline">Все направления в одной книге, по одному листу на направление.</p>
        )}
        {kind === "ranking" && format === "pdf" && (
          <>
            <GroupPicker groups={groups} index={index} onChange={setIndex} />
            <label className="field">
              Категория конкурса
              <select value={quota} onChange={(e) => setQuota(e.target.value)}>
                {Object.entries(quotaLabels).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}
        {kind === "1c" && (
          <div className="notice-inline">
            В пакет включаются только абитуриенты с внесённым приказом о
            зачислении. Файл содержит персональные данные и предназначен для
            внутренней передачи.
          </div>
        )}
        <label className="field">
          Формат
          <select value={format} onChange={(e) => setFormat(e.target.value)}>
            {(kind === "ranking"
              ? [
                  ["xlsx", "Excel (.xlsx)"],
                  ["pdf", "PDF (.pdf)"],
                ]
              : [
                  ["json", "JSON (.json)"],
                  ["xml", "XML (.xml)"],
                ]
            ).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        {demo && (
          <p className="form-hint">
            Для формирования отчёта{" "}
            <a href="#/login" onClick={onClose}>
              войдите в рабочую базу
            </a>
            .
          </p>
        )}
        {error && <ErrorState error={error} />}
        <div className="modal-footer">
          <button type="button" className="button" onClick={onClose}>
            Отмена
          </button>
          <button
            className="button primary"
            type="submit"
            disabled={busy || (kind === "ranking" && !groups.length)}
          >
            <ArrowDownToLine size={17} />
            {busy ? "Формируем…" : "Скачать файл"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
