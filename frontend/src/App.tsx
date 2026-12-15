import { useEffect, useState } from "react";
import {
  Activity,
  ArrowRight,
  Bell,
  CalendarDays,
  ChartColumn,
  CheckCircle2,
  ChevronDown,
  CircleHelp,
  FileBarChart2,
  FileText,
  FlaskConical,
  LayoutDashboard,
  LogIn,
  LogOut,
  Menu,
  Phone,
  Users,
  type LucideIcon,
} from "lucide-react";
import { useLoad, useStore } from "./store";
import {
  initials,
  type Activity as ActivityItem,
  type Page,
  type Result,
} from "./types";
import { demoDate } from "./demo";
import { Modal, PageHeading } from "./components/ui";
import { ActivityTable } from "./components/ActivityTable";
import { ImportModal } from "./components/ImportModal";
import { Dashboard } from "./pages/Dashboard";
import { Registry } from "./pages/Registry";
import { Rankings } from "./pages/Rankings";
import { Contracts } from "./pages/Contracts";
import { Calls } from "./pages/Calls";
import { Reports } from "./pages/Reports";
import { Login } from "./pages/Login";
import { RoleWorkspace } from "./pages/RoleWorkspace";

const pageHelp: Record<string, string> = {
  dashboard:
    "Здесь видны заявления, оплаты, заполненность программ и недавние действия. Чтобы загрузить заявления, нажмите «Загрузить Excel» и выберите книгу ЕПГУ в формате XLSX.",
  registry:
    "Найдите абитуриента по ФИО или номеру ЕПГУ. Откройте карточку, чтобы посмотреть данные и заявления, изменить личные сведения. Кнопка «Добавить абитуриента» создаёт карточку с первым заявлением.",
  contracts:
    "Найдите договор по номеру или ФИО. Откройте его, чтобы скачать Word, изменить этап и проверить оплату. Оплаты можно сверить по книге Excel с номерами договоров.",
  calls:
    "Укажите сроки изменения направления и оплаты, затем откройте результат звонка и сохраните итог разговора. Очередь формируется за семь дней до срока.",
  activity:
    "Здесь отображаются последние операции сотрудников. Используйте журнал, чтобы проверить, что загрузка или изменение было зарегистрировано.",
  rankings:
    "Выберите группу и категорию. Проверьте баллы, приоритеты, согласия и число мест. Откройте карточку по имени или выгрузите список.",
  reports:
    "Скачайте конкурсные списки, статистику, ведомость бухгалтерии или пакет данных для 1С. Проект приказа формируется на странице «Рейтинги».",
};

const navigation: { id: Page; label: string; icon: LucideIcon }[] = [
  { id: "dashboard", label: "Главное", icon: LayoutDashboard },
  { id: "registry", label: "Реестр", icon: Users },
  { id: "rankings", label: "Рейтинги", icon: ChartColumn },
  { id: "contracts", label: "Договоры", icon: FileText },
  { id: "calls", label: "Звонки", icon: Phone },
  { id: "reports", label: "Отчёты", icon: FileBarChart2 },
];

export default function App() {
  const { user } = useStore();
  return user.role_id === "editor" || user.role_id === "examiner" ? (
    <RoleWorkspace key={user.login} />
  ) : (
    <OperatorWorkspace />
  );
}

function OperatorWorkspace() {
  const { demo, user, year, setYear, logout, notices, api, dates } = useStore();
  const [route, setRoute] = useState(
    window.location.hash.replace("#/", "") || "dashboard",
  );
  const [mobile, setMobile] = useState(false);
  const [help, setHelp] = useState(false);
  const [importKind, setImportKind] = useState<"epgu" | "payments" | null>(
    null,
  );
  const [online, setOnline] = useState(true);
  const [bell, setBell] = useState(false);
  const [profile, setProfile] = useState(false);
  const events = useLoad<Result<ActivityItem>>("/activities?limit=3");
  const calls = useLoad<{ high: number; medium: number; normal: number }>(
    route === "dashboard" && !demo ? `/calls/queue?year=${year}&review=true&summary=true` : null,
  );
  const callCount = calls.data ? calls.data.high + calls.data.medium + calls.data.normal : undefined;
  useEffect(() => {
    const handler = () => {
      setRoute(window.location.hash.replace("#/", "") || "dashboard");
      setMobile(false);
      setBell(false);
      setProfile(false);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", handler);
    return () => window.removeEventListener("hashchange", handler);
  }, []);
  useEffect(() => {
    let active = true;
    const check = () => {
      if (demo) {
        setOnline(true);
        return;
      }
      api("/health")
        .then(() => {
          if (active) setOnline(true);
        })
        .catch(() => {
          if (active) setOnline(false);
        });
    };
    check();
    const interval = setInterval(check, 30000);
    return () => {
      active = false;
      clearInterval(interval);
    };
  }, [demo, api]);
  const now = new Date(
    demo
      ? demoDate + "T12:00:00"
      : new Date().toLocaleString("en-US", { timeZone: "Europe/Moscow" }),
  );
  const deadline = new Date(`${dates.change || `${year}-08-20`}T23:59:59`);
  const daysLeft = Math.max(
    0,
    Math.ceil((deadline.getTime() - now.getTime()) / 86400000),
  );
  const progress = Math.min(
    100,
    Math.max(
      0,
      ((now.getTime() - new Date(`${year}-06-20`).getTime()) /
        (deadline.getTime() - new Date(`${year}-06-20`).getTime())) *
        100,
    ),
  );
  const page = navigation.find((n) => n.id === route);
  const titles: Record<string, string> = {
    dashboard: "АИС Приёмная комиссия",
    registry: "Реестр абитуриентов",
    rankings: "Конкурсные рейтинги",
    contracts: "Работа с договорами",
    calls: "Работа с абитуриентами",
    reports: "Отчётность и аналитика",
    activity: "Журнал активности",
  };
  const importEpgu = () => setImportKind("epgu");
  const content =
    route === "dashboard" ? (
      <Dashboard onImport={importEpgu} callCount={callCount} />
    ) : route === "registry" || route === "registry/enrollment" ? (
      <Registry key={route} onImport={importEpgu} initialStatus={route === "registry/enrollment" ? "in_enrollment_order" : ""} />
    ) : route === "rankings" ? (
      <Rankings />
    ) : route === "contracts" ? (
      <Contracts onPayments={() => setImportKind("payments")} />
    ) : route === "calls" || route === "calls/import" || route.startsWith("calls/import/") ? (
      <Calls key={route} initialApplicationId={Number(route.split("/")[2]) || null} />
    ) : route === "reports" ? (
      <Reports />
    ) : route === "activity" ? (
      <>
        <PageHeading
          title="Активность сотрудников"
          subtitle="История операций и системных событий приёмной комиссии"
        />
        <ActivityTable full />
      </>
    ) : (
      <div className="not-found">
        <h1>Страница не найдена</h1>
        <p>Выберите раздел в боковом меню.</p>
        <a href="#/dashboard" className="button primary">
          На главную
        </a>
      </div>
    );
  return (
    <>
      {route === "login" || route.startsWith("login/") ? (
        <Login />
      ) : (
        <div className="app-shell">
          {mobile && (
            <button
              className="sidebar-backdrop"
              aria-label="Закрыть меню"
              onClick={() => setMobile(false)}
            />
          )}
          <aside className={`sidebar ${mobile ? "sidebar-open" : ""}`}>
            <a className="brand" href="#/dashboard">
              <span className="brand-mark">Б</span>
              <span>
                <strong>АИС ПК</strong>
                <small>БГТУ {year}</small>
              </span>
            </a>
            {(location.pathname === "/vuz" ||
              import.meta.env.BASE_URL === "/spo/") && (
              <a className="demo-connect" href="/">
                Выбрать Вуз или СПО
              </a>
            )}
            <div className="nav-section-label">Рабочее пространство</div>
            <nav aria-label="Основная навигация">
              {navigation.map(({ id, label, icon: Icon }) => (
                <a
                  key={id}
                  href={`#/${id}`}
                  className={`nav-item ${route === id ? "active" : ""}`}
                  aria-current={route === id ? "page" : undefined}
                >
                  <Icon size={19} strokeWidth={1.8} />
                  <span>{label}</span>
                  {id === "calls" && !!callCount && (
                    <span className="nav-count">{callCount}</span>
                  )}
                </a>
              ))}
            </nav>
            <div className="sidebar-bottom">
              <a href="#/calls" className="campaign-card">
                <div>
                  <CalendarDays size={17} />
                  <strong>Приём заявлений</strong>
                </div>
                <span>
                  {!dates.change
                    ? "Сроки пока не заданы"
                    : daysLeft
                      ? `До завершения ${daysLeft} дн.`
                      : "Приём заявлений завершён"}
                </span>
                {demo && (
                  <div className="campaign-progress">
                    <i style={{ width: `${progress}%` }} />
                  </div>
                )}
                <small>
                  {dates.change
                    ? `Завершение: ${deadline.toLocaleDateString("ru-RU", { day: "numeric", month: "long" })}`
                    : "Указать сроки в разделе «Звонки»"}
                </small>
              </a>
              {demo && (
                <a className="demo-connect" href="#/login">
                  <span>
                    <FlaskConical size={14} />
                    Демонстрационный режим
                  </span>
                  <strong>
                    Подключить рабочую базу
                    <ArrowRight size={13} />
                  </strong>
                </a>
              )}
              <button className="help-button" onClick={() => setHelp(true)}>
                <CircleHelp size={17} />
                Помощь и поддержка
              </button>
            </div>
            <div className="sidebar-version">
              <span className="tiny-dot" />
              АИС ПК <span>v0.2</span>
            </div>
          </aside>
          <div className="main-shell">
            <header className="topbar">
              <button
                className="icon-button mobile-menu"
                onClick={() => setMobile(!mobile)}
                aria-label="Открыть меню"
              >
                <Menu size={22} />
              </button>
              <div className="topbar-title">
                <strong>{titles[route] || "АИС Приёмная комиссия"}</strong>
                <label>
                  Приёмная кампания
                  <select
                    aria-label="Год приёмной кампании"
                    value={year}
                    onChange={(e) => setYear(Number(e.target.value))}
                  >
                    {Array.from({ length: 7 }, (_, i) => 2023 + i).map((y) => (
                      <option key={y}>{y}</option>
                    ))}
                  </select>
                  <ChevronDown size={11} />
                </label>
              </div>
              <div className="topbar-right">
                {(location.pathname === "/vuz" ||
                  import.meta.env.BASE_URL === "/spo/") && (
                  <a className="button small" href="/">
                    ВУЗ / СПО
                  </a>
                )}
                <button
                  className="icon-button"
                  aria-label="Справка по странице"
                  title="Справка по странице"
                  onClick={() => setHelp(true)}
                >
                  <CircleHelp size={20} />
                </button>
                {demo && (
                  <a className="demo-label" href="#/login">
                    <FlaskConical size={12} />
                    Демо-режим
                  </a>
                )}
                <span className={`system-status ${!online ? "offline" : ""}`}>
                  <span />
                  {online ? "Система работает" : "Сервер недоступен"}
                </span>
                <div className="popover-wrap">
                  <button
                    className={`icon-button notification-button ${bell ? "pressed" : ""}`}
                    onClick={() => {
                      setBell(!bell);
                      setProfile(false);
                    }}
                    aria-label="Уведомления"
                    aria-expanded={bell}
                  >
                    <Bell size={21} />
                    <i />
                  </button>
                  {bell && (
                    <>
                      <button
                        className="popover-dismiss"
                        tabIndex={-1}
                        aria-label="Закрыть уведомления"
                        onClick={() => setBell(false)}
                      />
                      <div className="popover notification-popover">
                        <div className="popover-heading">
                          <strong>Последние события</strong>
                          <span>{events.data?.total || 0}</span>
                        </div>
                        {events.data?.items.length ? (
                          events.data.items.map((e) => (
                            <div className="notification-item" key={e.id}>
                              <span className="notification-symbol">
                                <Activity size={15} />
                              </span>
                              <div>
                                <strong>{e.action}</strong>
                                <p>{e.object}</p>
                                <small>
                                  {new Date(e.at).toLocaleString("ru-RU", {
                                    day: "numeric",
                                    month: "short",
                                    hour: "2-digit",
                                    minute: "2-digit",
                                    timeZone: "Europe/Moscow",
                                  })}
                                </small>
                              </div>
                            </div>
                          ))
                        ) : (
                          <p className="popover-empty">
                            Новых событий пока нет
                          </p>
                        )}
                        <a href="#/activity" className="popover-link">
                          Открыть журнал
                          <ArrowRight size={14} />
                        </a>
                      </div>
                    </>
                  )}
                </div>
                <span className="header-separator" />
                <div className="popover-wrap">
                  <button
                    className="profile-button"
                    onClick={() => {
                      setProfile(!profile);
                      setBell(false);
                    }}
                    aria-expanded={profile}
                  >
                    <span className="avatar avatar-0">
                      {initials(user.display_name)}
                    </span>
                    <span>
                      <strong>{user.display_name}</strong>
                      <small>{user.role}</small>
                    </span>
                    <ChevronDown size={13} />
                  </button>
                  {profile && (
                    <>
                      <button
                        className="popover-dismiss"
                        tabIndex={-1}
                        aria-label="Закрыть меню профиля"
                        onClick={() => setProfile(false)}
                      />
                      <div className="popover profile-popover">
                        <strong>{user.display_name}</strong>
                        <p>
                          {demo ? "Демонстрационные данные" : "Сотрудник БГТУ"}
                        </p>
                        {demo ? (
                          <a href="#/login">
                            <LogIn size={16} />
                            Войти в рабочую базу
                          </a>
                        ) : (
                          <button
                            onClick={() => {
                              logout();
                              setProfile(false);
                              window.location.hash = "/login";
                            }}
                          >
                            <LogOut size={16} />
                            Выйти из системы
                          </button>
                        )}
                      </div>
                    </>
                  )}
                </div>
              </div>
            </header>
            <main
              className={`main-content page-${page?.id || route}`}
              key={`${route}-${year}`}
            >
              {content}
            </main>
            <footer className="app-footer">
              <span>© {year} БГТУ. АИС Приёмная комиссия</span>
              <button onClick={() => setHelp(true)}>
                Нужна помощь?
                <CircleHelp size={13} />
              </button>
            </footer>
          </div>
        </div>
      )}
      <div className="toast-container" aria-live="polite">
        {notices.map((n) => (
          <div className={`toast toast-${n.kind}`} key={n.id}>
            {n.kind === "success" ? (
              <CheckCircle2 size={19} />
            ) : (
              <CircleHelp size={19} />
            )}
            <span>{n.message}</span>
          </div>
        ))}
      </div>
      {importKind && (
        <ImportModal kind={importKind} onClose={() => setImportKind(null)} />
      )}
      {help && (
        <Modal
          title="Справка по странице"
          subtitle={titles[route] || titles.dashboard}
          onClose={() => setHelp(false)}
        >
          <p>{pageHelp[route] || pageHelp.dashboard}</p>
          <div className="modal-footer">
            <button className="button primary" onClick={() => setHelp(false)}>
              Всё понятно
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
