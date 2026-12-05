"""ИИ-модуль: собственная модель машинного обучения (scikit-learn).

Что делает ИИ:
1. RandomForestClassifier по телеметрии из базы данных определяет класс
   состояния оборудования (Төмен / Орташа / Жоғары / Сыни) и вероятности
   классов. Из них получается оценка вероятности отказа P (1..5) для
   матрицы рисков и столбец «снижение риска» для TOPSIS.
2. IsolationForest (модель «нормального режима») отмечает подозрительные
   точки на графике.
3. Линейная регрессия по последним точкам даёт прогноз: когда параметр
   выйдет за допустимый предел.

Модель обучается при запуске на смоделированных рядах телеметрии
(фиксированный seed, поэтому результат воспроизводим). Это ограничение
честно показывается пользователю в интерфейсе.
"""
from datetime import date

import numpy as np
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.metrics import accuracy_score
from sklearn.model_selection import train_test_split

from decision import LEVELS

MIN_POINTS = 8            # меньше точек — анализ недостоверен
FORECAST_STEPS = 12       # прогноз на 12 шагов вперёд (6 часов при шаге 30 мин)

FEATURES = ["out_share", "max_dev", "trend", "volatility", "last_dev"]
FEATURE_LABELS = {
    "out_share": "Шектен тыс өлшемдер үлесі",
    "max_dev": "Шектен ең үлкен ауытқу",
    "trend": "Шекке қарай жылжу тренді",
    "volatility": "Өлшемдердің тұрақсыздығы",
    "last_dev": "Соңғы өлшемдердің шекке жақындығы",
}

RECOMMENDATIONS = {
    "Төмен": "Жабдық қалыпты режимде жұмыс істеп тұр. Жоспарлы бақылауды жалғастыру жеткілікті.",
    "Орташа": "Көрсеткіштер рұқсат етілген шекке жақындап келеді. Жақын арада диагностика жүргізу ұсынылады.",
    "Жоғары": "Өлшемдер рұқсат етілген аралықтан шығып жатыр. Инженер тексеруін және жөндеу жұмысын жоспарлау қажет.",
    "Сыни": "Тұрақты шектен шығу байқалады. Жабдықты жедел тексеріп, жөндеу немесе ауыстыру туралы шешім қабылдау керек.",
}

LIMITATIONS = (
    "Шектеулер: үлгі симуляцияланған телеметрия қатарларында оқытылған (RandomForest). "
    "Баға тек қысым мен температураға сүйенеді; діріл, ток және басқа параметрлер "
    "ескерілмейді. Бұл — ұсыныс, соңғы шешімді инженер қабылдайды."
)


def fmt(value, digits=1) -> str:
    """Число с десятичной запятой, как принято в интерфейсе."""
    return f"{value:.{digits}f}".replace(".", ",")


# ------------------------------------------------------------- признаки

def _channel_features(x: np.ndarray) -> list:
    """Признаки одного канала в нормированном виде (0 — нижняя граница, 1 — верхняя)."""
    n = len(x)
    t = np.linspace(0.0, 1.0, n)
    dev = np.maximum(0.0, np.maximum(x - 1.0, -x))     # выход за пределы
    dist = np.abs(x - 0.5) * 2.0                       # 0 — центр, 1 — граница
    slope = np.polyfit(t, dist, 1)[0]                  # движение к границе
    resid = x - np.polyval(np.polyfit(t, x, 1), t)     # колебания вокруг тренда
    return [float((dev > 0).mean()), float(dev.max()), float(slope),
            float(resid.std()), float(dist[-5:].mean())]


def extract_features(p_norm: np.ndarray, t_norm: np.ndarray) -> np.ndarray:
    """Берём худший из двух каналов (давление и температура) по каждому признаку."""
    return np.maximum(_channel_features(p_norm), _channel_features(t_norm))


def _simulate(state: int, rng, n=48):
    """Моделирует нормированный ряд телеметрии для состояния 0..3."""
    t = np.linspace(0.0, 1.0, n)

    def normal():
        return rng.uniform(0.3, 0.7) + rng.normal(0, rng.uniform(0.015, 0.045), n)

    main = normal()
    if state == 1:                                   # медленный дрейф к границе
        start, end = rng.uniform(0.45, 0.65), rng.uniform(0.86, 0.99)
        main = start + (end - start) * t + rng.normal(0, rng.uniform(0.015, 0.035), n)
    elif state == 2:
        if rng.random() < 0.5:                       # дрейф с выходом за предел
            start, end = rng.uniform(0.5, 0.7), rng.uniform(1.03, 1.12)
            main = start + (end - start) * t + rng.normal(0, rng.uniform(0.02, 0.04), n)
        else:                                        # отдельные всплески
            k = int(rng.integers(3, 7))
            idx = rng.choice(np.arange(n // 2, n), k, replace=False)
            main[idx] = rng.uniform(1.04, 1.20, k)
    elif state == 3:                                 # устойчивый рост за предел
        start, end = rng.uniform(0.55, 0.8), rng.uniform(1.18, 1.40)
        knee = rng.uniform(0.35, 0.6)
        main = np.where(t < knee,
                        start + (1.0 - start) * t / knee,
                        1.0 + (end - 1.0) * (t - knee) / (1.0 - knee))
        main = main + rng.normal(0, rng.uniform(0.03, 0.06), n)
    if rng.random() < 0.5:                           # отклонение вниз вместо вверх
        main = 1.0 - main
    other = normal()
    return (main, other) if rng.random() < 0.5 else (other, main)


# ---------------------------------------------------------------- модель

class AIEngine:
    """Обученная модель + функции анализа телеметрии."""

    def __init__(self, n_samples=900, seed=42):
        rng = np.random.default_rng(seed)
        X, y, normal_points = [], [], []
        for k in range(n_samples):
            state = k % 4
            p, t = _simulate(state, rng)
            X.append(extract_features(p, t))
            y.append(state)
            if state == 0:
                normal_points.append(np.column_stack([p, t]))
        X, y = np.array(X), np.array(y)

        # 75 % данных — обучение, 25 % — проверка точности
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.25, random_state=seed, stratify=y)
        self.model = RandomForestClassifier(
            n_estimators=120, max_depth=8, random_state=seed)
        self.model.fit(X_train, y_train)
        self.accuracy = float(accuracy_score(y_test, self.model.predict(X_test)))
        self.train_size = len(X_train)
        self.test_size = len(X_test)
        self.importances = dict(zip(FEATURES, self.model.feature_importances_))
        self.baseline = dict(zip(FEATURES, X[y == 0].mean(axis=0)))   # «норма»

        # Детектор аномалий учится только на точках нормального режима
        self.detector = IsolationForest(
            n_estimators=100, contamination=0.01, random_state=seed)
        self.detector.fit(np.vstack(normal_points))

    # ------------------------------------------------------------ анализ
    def analyze(self, eq, rows, today=None) -> dict:
        """Анализ оборудования eq по строкам телеметрии rows из базы данных."""
        n = len(rows)
        if n < MIN_POINTS:
            return {"ok": False, "n": n, "message": (
                f"Талдау үшін кемінде {MIN_POINTS} өлшем қажет (қазір: {n}). "
                "Өлшем қосыңыз немесе сынақ сценарийін жүктеңіз.")}

        pressure = np.array([r["pressure"] for r in rows], dtype=float)
        temperature = np.array([r["temperature"] for r in rows], dtype=float)
        p_width = (eq["p_max"] - eq["p_min"]) or 1.0
        t_width = (eq["t_max"] - eq["t_min"]) or 1.0
        p_norm = (pressure - eq["p_min"]) / p_width
        t_norm = (temperature - eq["t_min"]) / t_width

        feats = extract_features(p_norm, t_norm)
        proba = self.model.predict_proba([feats])[0]
        level_index = int(np.argmax(proba))
        level = LEVELS[level_index]

        # Ожидаемый класс (0..3) → оценка вероятности отказа P (1..5)
        expected = float(np.dot(proba, np.arange(4)))
        prob_score = 1 + int(round(expected * 4 / 3))
        today = today or date.today().isoformat()
        overdue = bool(eq["next_service"]) and eq["next_service"] < today
        if overdue:
            prob_score = min(5, prob_score + 1)

        out_p = (p_norm < 0) | (p_norm > 1)
        out_t = (t_norm < 0) | (t_norm > 1)
        novel = self.detector.predict(np.column_stack([p_norm, t_norm])) == -1
        anomaly_idx = [int(i) for i in np.where(out_p | out_t | novel)[0]]

        features = dict(zip(FEATURES, (float(v) for v in feats)))
        explanation = [
            f"{FEATURE_LABELS[name]}: {fmt(features[name], 2)} "
            f"(қалыпты режимде ≈ {fmt(self.baseline[name], 2)}; "
            f"үлгідегі маңызы {fmt(self.importances[name] * 100, 0)} %)"
            for name in FEATURES
        ]
        if overdue:
            explanation.append(
                "Жоспарлы қызмет көрсету мерзімі өтіп кеткен, сондықтан P бағасы 1-ге арттырылды.")

        return {
            "ok": True, "n": n,
            "features": features, "proba": [float(v) for v in proba],
            "level": level, "level_index": level_index,
            "prob_score": prob_score, "overdue": overdue,
            "anomaly_idx": anomaly_idx,
            "out_count": int((out_p | out_t).sum()),
            "last_out": self._last_out(rows, eq, out_p, out_t),
            "forecast": [
                self._forecast(pressure, eq["p_min"], eq["p_max"], "Қысым", "бар"),
                self._forecast(temperature, eq["t_min"], eq["t_max"], "Температура", "°C"),
            ],
            "explanation": explanation,
            "recommendation": RECOMMENDATIONS[level],
            "limitations": LIMITATIONS,
        }

    @staticmethod
    def _last_out(rows, eq, out_p, out_t):
        """Последняя точка вне допустимого диапазона — для журнала аномалий."""
        idx = np.where(out_p | out_t)[0]
        if len(idx) == 0:
            return None
        i = int(idx[-1])
        if out_p[i]:
            value, lo, hi, sign = rows[i]["pressure"], eq["p_min"], eq["p_max"], "Қысым ауытқуы"
        else:
            value, lo, hi, sign = (rows[i]["temperature"], eq["t_min"], eq["t_max"],
                                   "Температура ауытқуы")
        limit = hi if value > hi else lo
        percent = (value - limit) / (abs(limit) or 1.0) * 100
        change = f"{'+' if percent >= 0 else '−'}{fmt(abs(percent), 1)} %"
        return {"ts": rows[i]["ts"], "sign": sign, "change": change}

    @staticmethod
    def _forecast(values, lo, hi, name, unit) -> str:
        """Линейный прогноз по последним 12 точкам (шаг между точками — 30 минут)."""
        tail = values[-12:]
        last = float(tail[-1])
        if last > hi:
            return f"{name} жоғарғы шектен асып тұр: {fmt(last)} {unit} (шек {fmt(hi)} {unit})."
        if last < lo:
            return f"{name} төменгі шектен түсіп кетті: {fmt(last)} {unit} (шек {fmt(lo)} {unit})."
        x = np.arange(len(tail))
        slope, intercept = np.polyfit(x, tail, 1)
        for step in range(1, FORECAST_STEPS + 1):
            predicted = slope * (len(tail) - 1 + step) + intercept
            hours = fmt(step * 0.5)
            if predicted > hi:
                return (f"{name} шамамен {hours} сағаттан кейін жоғарғы шектен "
                        f"({fmt(hi)} {unit}) асуы мүмкін.")
            if predicted < lo:
                return (f"{name} шамамен {hours} сағаттан кейін төменгі шектен "
                        f"({fmt(lo)} {unit}) түсуі мүмкін.")
        return f"{name} алдағы 6 сағатта рұқсат етілген аралықта қалады (қазір {fmt(last)} {unit})."
