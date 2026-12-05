"""Методы принятия решений: матрица рисков R = P × I и метод TOPSIS.

Модуль не зависит от интерфейса и базы данных, поэтому его легко
проверять тестами и объяснять на защите.
"""
import numpy as np

# Уровни риска (от низкого к критическому)
LEVELS = ["Төмен", "Орташа", "Жоғары", "Сыни"]

# ----------------------------------------------------------------- риск

def risk_score(prob: int, impact: int) -> int:
    """R = P × I, где P — вероятность (1..5), I — влияние (1..5)."""
    if not (1 <= prob <= 5 and 1 <= impact <= 5):
        raise ValueError("P және I мәндері 1 мен 5 аралығында болуы керек")
    return prob * impact


def risk_level(score: int) -> str:
    """Перевод числа R (1..25) в словесный уровень риска."""
    if score <= 4:
        return LEVELS[0]      # Төмен
    if score <= 9:
        return LEVELS[1]      # Орташа
    if score <= 15:
        return LEVELS[2]      # Жоғары
    return LEVELS[3]          # Сыни


# --------------------------------------------------------------- TOPSIS

ALTERNATIVES = ["Диагностика", "Жөндеу", "Ауыстыру"]

# (название критерия, True — «чем больше, тем лучше»)
CRITERIA = [
    ("Құны, млн ₸", False),
    ("Тоқтап тұру, сағ", False),
    ("Тәуекелді төмендету, %", True),
    ("Ресурсты ұзарту, ай", True),
]
DEFAULT_WEIGHTS = [0.25, 0.20, 0.35, 0.20]

# Насколько (в %) каждая альтернатива снижает риск при разном
# состоянии оборудования: столбцы — Төмен, Орташа, Жоғары, Сыни.
_RISK_REDUCTION = np.array([
    [70, 55, 35, 15],   # диагностика помогает, пока проблема небольшая
    [50, 70, 75, 60],   # ремонт
    [60, 80, 90, 95],   # замена
], dtype=float)
_COST = [0.4, 2.5, 12.0]       # млн тенге
_DOWNTIME = [2, 16, 48]        # часы простоя
_RESOURCE = [3, 18, 60]        # на сколько месяцев продлевается ресурс


def build_matrix(proba) -> list:
    """Матрица решений 3×4 для TOPSIS.

    Столбец «снижение риска» рассчитывается из вероятностей классов,
    которые выдал ИИ: так результат ИИ напрямую влияет на выбор решения.
    """
    proba = np.asarray(proba, dtype=float)
    reduction = _RISK_REDUCTION @ proba
    return [
        [_COST[i], _DOWNTIME[i], round(float(reduction[i]), 1), _RESOURCE[i]]
        for i in range(len(ALTERNATIVES))
    ]


def topsis(matrix, weights, benefit) -> dict:
    """Классический TOPSIS.

    matrix  — альтернативы × критерии;
    weights — веса критериев (нормируются до суммы 1);
    benefit — для каждого критерия True (максимизируем) или False.
    Возвращает все промежуточные шаги, чтобы их можно было показать.
    """
    m = np.asarray(matrix, dtype=float)
    w = np.asarray(weights, dtype=float)
    ben = np.asarray(benefit, dtype=bool)
    if m.ndim != 2 or m.shape[0] < 2:
        raise ValueError("Кемінде екі балама қажет")
    if m.shape[1] != len(w) or m.shape[1] != len(ben):
        raise ValueError("Өлшемдер саны салмақтар санына сәйкес келмейді")
    if (m < 0).any() or (w < 0).any():
        raise ValueError("Мәндер мен салмақтар теріс болмауы керек")
    if w.sum() <= 0:
        raise ValueError("Салмақтардың қосындысы нөлден үлкен болуы керек")

    w = w / w.sum()                                  # 1) нормируем веса
    norms = np.sqrt((m ** 2).sum(axis=0))
    norms[norms == 0] = 1.0
    r = m / norms                                    # 2) векторная нормализация
    v = r * w                                        # 3) взвешенная матрица
    ideal = np.where(ben, v.max(axis=0), v.min(axis=0))   # 4) идеальное решение
    anti = np.where(ben, v.min(axis=0), v.max(axis=0))    #    и антиидеальное
    d_plus = np.sqrt(((v - ideal) ** 2).sum(axis=1))      # 5) расстояния
    d_minus = np.sqrt(((v - anti) ** 2).sum(axis=1))
    denom = d_plus + d_minus
    closeness = np.where(denom > 0, d_minus / np.where(denom > 0, denom, 1), 0.5)
    ranking = [int(i) for i in np.argsort(-closeness, kind="stable")]  # 6) рейтинг
    return {
        "weights": w, "normalized": r, "weighted": v,
        "ideal": ideal, "anti": anti,
        "d_plus": d_plus, "d_minus": d_minus,
        "closeness": closeness, "ranking": ranking, "best": ranking[0],
    }
