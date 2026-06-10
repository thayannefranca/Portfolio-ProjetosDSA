from __future__ import annotations

import argparse
import json
import math
import random
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import matplotlib.pyplot as plt
import pandas as pd


def import_simpy_package():
    """Import the external SimPy package even if a local file is named simpy.py."""
    import importlib
    import sys

    # Remove temporariamente caminhos locais para evitar conflito com um arquivo local chamado simpy.py
    script_dir = str(Path(__file__).resolve().parent)
    original_path = list(sys.path)
    local_paths_to_remove = {"", script_dir}
    sys.path = [path for path in sys.path if path not in local_paths_to_remove]
    try:
        module = importlib.import_module("simpy")
    finally:
        sys.path = original_path

    if not hasattr(module, "Environment"):
        raise ImportError(
            "The external SimPy package was not imported correctly. "
            "Check if there is a local file named simpy.py shadowing the package."
        )
    return module


simpy = import_simpy_package()


RANDOM_SEED = 42
DEFAULT_OUTPUT_DIR = Path("outputs_v3")
REAL_PRODUCTION_SHEETS = ["Agosto", "Setembro", "Outubro", "Novembro"]
TOTAL_SHEET = "TOTAL"
UPH_SHEET = "TAbela UPH"


@dataclass
class SimulationConfig:
    """Global simulation parameters."""

    output_dir: Path = DEFAULT_OUTPUT_DIR
    shifts_per_day: int = 2
    hours_per_shift: int = 8
    demand_scale: float = 1.0
    max_wip_per_line: int = 4
    operators_per_concurrent_unit: float = 8.0
    default_uph: float = 50.0
    setup_time_same_lob_min: float = 5.0
    setup_time_different_lob_min: float = 12.0
    release_policy: str = "spread"  # spread or immediate
    random_seed: int = RANDOM_SEED

    @property
    def available_minutes(self) -> int:
        # Calcula o tempo disponível total do dia simulado em minutos
        return self.shifts_per_day * self.hours_per_shift * 60


@dataclass
class ProductProfile:
    """Product/family profile built from real production history."""

    family: str
    lob: str
    total_qty: int
    total_fail: int
    active_days: int
    avg_daily_qty: float
    fail_rate: float
    variability: float
    abc_class: str
    observed_uph: float
    table_uph: float
    process_time_min: float
    preferred_line: str


@dataclass
class LineProfile:
    """Production line profile built from real production history and UPH table."""

    line_id: str
    total_qty: int
    active_days: int
    active_hours: int
    avg_hourly_qty: float
    max_hourly_qty: float
    distinct_families: int
    avg_hc: float
    max_wip: int


@dataclass
class RuntimeLine:
    """Runtime state for a SimPy production line."""

    env: simpy.Environment
    profile: LineProfile
    resource: simpy.Resource
    busy_time: float = 0.0
    completed_units: int = 0
    started_units: int = 0


def clean_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Remove empty/unnamed columns and normalize column names."""
    df = df.dropna(axis=1, how="all").copy()
    df = df.loc[:, ~df.columns.astype(str).str.startswith("Unnamed")]
    df.columns = [str(col).strip().upper() for col in df.columns]
    return df


def read_real_hourly_production(excel_path: Path, prefer_total_sheet: bool = True) -> pd.DataFrame:
    """Read hourly production records from the real Excel file.

    The workbook has one consolidated sheet named TOTAL and also monthly sheets.
    By default, this function uses TOTAL because it already joins the months.
    If TOTAL is not available, it falls back to the monthly sheets.
    """
    # Tenta primeiro ler a aba consolidada TOTAL
    if prefer_total_sheet:
        try:
            df = pd.read_excel(excel_path, sheet_name=TOTAL_SHEET, header=1)
            df = clean_columns(df)
            if not df.empty and {"LINE", "LOB", "FAMILY", "DIA", "HORA", "QTY"}.issubset(df.columns):
                return normalize_production_df(df)
        except Exception:
            pass

    # Caso a aba TOTAL não esteja disponível, junta as abas mensais
    frames = []
    for sheet in REAL_PRODUCTION_SHEETS:
        try:
            df = pd.read_excel(excel_path, sheet_name=sheet, header=1)
            df = clean_columns(df)
            if not df.empty:
                df["SOURCE_SHEET"] = sheet
                frames.append(df)
        except Exception:
            continue

    if not frames:
        raise ValueError("No production sheets were found. Expected TOTAL or monthly sheets.")

    return normalize_production_df(pd.concat(frames, ignore_index=True))


def normalize_production_df(df: pd.DataFrame) -> pd.DataFrame:
    """Type-cast and filter the real production table."""
    required = ["LINE", "LOB", "FAMILY", "DIA", "HORA", "TURNO", "QTY", "QTY_FAIL"]
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"Missing production columns: {missing}")

    # Mantém apenas as colunas necessárias e padroniza tipos
    result = df[required].copy()
    result["LINE"] = result["LINE"].astype(str).str.strip()
    result["LOB"] = result["LOB"].astype(str).str.strip()
    result["FAMILY"] = result["FAMILY"].astype(str).str.strip()
    result["DIA"] = pd.to_datetime(result["DIA"], errors="coerce")
    result["HORA"] = pd.to_numeric(result["HORA"], errors="coerce")
    result["TURNO"] = pd.to_numeric(result["TURNO"], errors="coerce")
    result["QTY"] = pd.to_numeric(result["QTY"], errors="coerce").fillna(0).astype(int)
    result["QTY_FAIL"] = pd.to_numeric(result["QTY_FAIL"], errors="coerce").fillna(0).astype(int)

    # Remove linhas inválidas e mantém apenas registros com produção positiva
    result = result.dropna(subset=["LINE", "LOB", "FAMILY", "DIA", "HORA"])
    result = result[result["QTY"] > 0].reset_index(drop=True)
    result["DATE"] = result["DIA"].dt.date.astype(str)
    return result


def read_uph_table(excel_path: Path) -> pd.DataFrame:
    """Read the UPH table with family, line, UPH, time and headcount."""
    df = pd.read_excel(excel_path, sheet_name=UPH_SHEET, header=1)
    df = clean_columns(df)
    required = ["FAMILY", "LOB", "LINE", "UPH", "TEMPO", "HC"]
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"Missing UPH columns: {missing}")

    # A tabela UPH informa produtividade, tempo e headcount por família/linha
    result = df[required + (["MIN_HC"] if "MIN_HC" in df.columns else [])].copy()
    result["FAMILY"] = result["FAMILY"].astype(str).str.strip()
    result["LOB"] = result["LOB"].astype(str).str.strip()
    result["LINE"] = result["LINE"].astype(str).str.strip()
    for col in ["UPH", "TEMPO", "HC", "MIN_HC"]:
        if col in result.columns:
            result[col] = pd.to_numeric(result[col], errors="coerce")
    result = result.dropna(subset=["FAMILY", "LINE"])
    return result.reset_index(drop=True)


def classify_abc_from_volume(df: pd.DataFrame, key_col: str, qty_col: str) -> pd.DataFrame:
    """Add ABC class based on cumulative volume."""
    result = df.sort_values(qty_col, ascending=False).reset_index(drop=True).copy()
    total = result[qty_col].sum()
    result["volume_share"] = result[qty_col] / total if total else 0
    result["cumulative_share"] = result["volume_share"].cumsum()

    # Classificação ABC: A concentra maior volume, B intermediário, C menor volume
    def to_class(value: float) -> str:
        if value <= 0.80:
            return "A"
        if value <= 0.95:
            return "B"
        return "C"

    result["abc_class"] = result["cumulative_share"].apply(to_class)
    return result


def build_product_profiles(production_df: pd.DataFrame, uph_df: pd.DataFrame, config: SimulationConfig) -> List[ProductProfile]:
    """Create product profiles from real production and UPH data."""
    # Agrega produção real por família, LOB e data
    daily = (
        production_df.groupby(["FAMILY", "LOB", "DATE"], as_index=False)
        .agg(daily_qty=("QTY", "sum"), daily_fail=("QTY_FAIL", "sum"))
    )

    # Calcula estatísticas históricas por família de produto
    product_base = (
        daily.groupby(["FAMILY", "LOB"], as_index=False)
        .agg(
            total_qty=("daily_qty", "sum"),
            total_fail=("daily_fail", "sum"),
            active_days=("DATE", "nunique"),
            avg_daily_qty=("daily_qty", "mean"),
            std_daily_qty=("daily_qty", "std"),
        )
    )
    product_base["std_daily_qty"] = product_base["std_daily_qty"].fillna(0)
    product_base["variability"] = (product_base["std_daily_qty"] / product_base["avg_daily_qty"].replace(0, pd.NA)).fillna(0)
    product_base["fail_rate"] = product_base["total_fail"] / product_base["total_qty"].replace(0, pd.NA)
    product_base["fail_rate"] = product_base["fail_rate"].fillna(0)

    product_base = classify_abc_from_volume(product_base, "FAMILY", "total_qty")

    observed = (
        production_df.groupby(["FAMILY", "LOB"], as_index=False)
        .agg(observed_uph=("QTY", "mean"))
    )

    uph_family = (
        uph_df.groupby(["FAMILY", "LOB"], as_index=False)
        .agg(table_uph=("UPH", "mean"), table_tempo=("TEMPO", "mean"))
    )

    # Identifica a linha em que cada família teve maior volume histórico
    preferred_line = (
        production_df.groupby(["FAMILY", "LINE"], as_index=False)["QTY"].sum()
        .sort_values(["FAMILY", "QTY"], ascending=[True, False])
        .drop_duplicates("FAMILY")
        .rename(columns={"LINE": "preferred_line"})[["FAMILY", "preferred_line"]]
    )

    merged = product_base.merge(observed, on=["FAMILY", "LOB"], how="left")
    merged = merged.merge(uph_family, on=["FAMILY", "LOB"], how="left")
    merged = merged.merge(preferred_line, on="FAMILY", how="left")

    profiles = []
    for row in merged.itertuples(index=False):
        table_uph = float(row.table_uph) if pd.notna(row.table_uph) and row.table_uph > 0 else config.default_uph
        observed_uph = float(row.observed_uph) if pd.notna(row.observed_uph) and row.observed_uph > 0 else table_uph

        # Define o tempo de processo usando a tabela real; se não existir, estima via UPH
        if pd.notna(row.table_tempo) and row.table_tempo > 0:
            process_time_min = float(row.table_tempo)
        else:
            process_time_min = 60.0 / table_uph if table_uph > 0 else 60.0 / config.default_uph

        profiles.append(
            ProductProfile(
                family=str(row.FAMILY),
                lob=str(row.LOB),
                total_qty=int(row.total_qty),
                total_fail=int(row.total_fail),
                active_days=int(row.active_days),
                avg_daily_qty=float(row.avg_daily_qty),
                fail_rate=float(row.fail_rate),
                variability=float(row.variability),
                abc_class=str(row.abc_class),
                observed_uph=observed_uph,
                table_uph=table_uph,
                process_time_min=process_time_min,
                preferred_line=str(row.preferred_line),
            )
        )

    return sorted(profiles, key=lambda p: p.total_qty, reverse=True)


def build_line_profiles(production_df: pd.DataFrame, uph_df: pd.DataFrame, config: SimulationConfig) -> Dict[str, LineProfile]:
    """Create line profiles from real production and UPH data."""
    # Resume o histórico de produção por linha
    base = (
        production_df.groupby("LINE", as_index=False)
        .agg(
            total_qty=("QTY", "sum"),
            active_days=("DATE", "nunique"),
            active_hours=("HORA", "count"),
            avg_hourly_qty=("QTY", "mean"),
            max_hourly_qty=("QTY", "max"),
            distinct_families=("FAMILY", "nunique"),
        )
    )

    hc = uph_df.groupby("LINE", as_index=False).agg(avg_hc=("HC", "mean"))
    merged = base.merge(hc, on="LINE", how="left")

    profiles = {}
    for row in merged.itertuples(index=False):
        avg_hc = float(row.avg_hc) if pd.notna(row.avg_hc) and row.avg_hc > 0 else config.operators_per_concurrent_unit

        # Estima o WIP máximo da linha a partir do headcount médio
        estimated_wip = max(1, math.ceil(avg_hc / config.operators_per_concurrent_unit))
        max_wip = max(1, min(config.max_wip_per_line, estimated_wip))

        profiles[str(row.LINE)] = LineProfile(
            line_id=str(row.LINE),
            total_qty=int(row.total_qty),
            active_days=int(row.active_days),
            active_hours=int(row.active_hours),
            avg_hourly_qty=float(row.avg_hourly_qty),
            max_hourly_qty=float(row.max_hourly_qty),
            distinct_families=int(row.distinct_families),
            avg_hc=avg_hc,
            max_wip=max_wip,
        )

    return profiles


def select_simulation_date(production_df: pd.DataFrame, requested_date: Optional[str]) -> str:
    """Select a real production date for the PoC daily simulation."""
    available_dates = sorted(production_df["DATE"].dropna().unique())
    if not available_dates:
        raise ValueError("No valid production dates were found.")

    # Se o usuário informou uma data, valida se ela existe nos dados reais
    if requested_date:
        if requested_date not in available_dates:
            raise ValueError(f"Date {requested_date} not found. Available range: {available_dates[0]} to {available_dates[-1]}.")
        return requested_date

    # Caso nenhuma data seja informada, usa a última data disponível
    return available_dates[-1]


def build_daily_plan(production_df: pd.DataFrame, selected_date: str, config: SimulationConfig) -> pd.DataFrame:
    """Build a daily line-family plan from a real production date."""
    day_df = production_df[production_df["DATE"] == selected_date].copy()
    if day_df.empty:
        raise ValueError(f"No production rows found for {selected_date}.")

    # Agrupa a demanda real do dia por linha, LOB e família
    plan = (
        day_df.groupby(["LINE", "LOB", "FAMILY"], as_index=False)
        .agg(planned_qty=("QTY", "sum"), planned_fail=("QTY_FAIL", "sum"))
        .sort_values(["LINE", "LOB", "FAMILY"])
    )

    # Permite aumentar ou reduzir a demanda com um fator de escala
    plan["planned_qty"] = (plan["planned_qty"] * config.demand_scale).round().astype(int)
    plan = plan[plan["planned_qty"] > 0].reset_index(drop=True)
    plan["selected_date"] = selected_date
    return plan


def get_process_parameters(
    line_id: str,
    family: str,
    lob: str,
    product_profiles: Dict[str, ProductProfile],
    uph_df: pd.DataFrame,
    config: SimulationConfig,
) -> Tuple[float, float, float]:
    """Return process time, UPH and variability for a line-family pair."""
    pair = uph_df[(uph_df["LINE"] == line_id) & (uph_df["FAMILY"] == family)]
    profile = product_profiles.get(family)

    # Prioriza parâmetros específicos da combinação linha-família
    if not pair.empty:
        tempo = pd.to_numeric(pair["TEMPO"], errors="coerce").dropna()
        uph = pd.to_numeric(pair["UPH"], errors="coerce").dropna()
        if not tempo.empty and tempo.mean() > 0:
            process_time = float(tempo.mean())
        elif not uph.empty and uph.mean() > 0:
            process_time = 60.0 / float(uph.mean())
        else:
            process_time = profile.process_time_min if profile else 60.0 / config.default_uph
        uph_value = float(uph.mean()) if not uph.empty and uph.mean() > 0 else (profile.table_uph if profile else config.default_uph)
    elif profile:
        process_time = profile.process_time_min
        uph_value = profile.table_uph
    else:
        process_time = 60.0 / config.default_uph
        uph_value = config.default_uph

    variability = profile.variability if profile else 0.15
    return process_time, uph_value, variability


def setup_time_between_lobs(previous_lob: Optional[str], current_lob: str, config: SimulationConfig) -> float:
    """Simple setup estimate between batches.

    This PoC does not know the real setup matrix yet. The rule is intentionally
    simple: lower setup inside the same LOB, higher setup when the LOB changes.
    """
    if previous_lob is None:
        return 0.0
    if previous_lob == current_lob:
        return config.setup_time_same_lob_min
    return config.setup_time_different_lob_min


def produce_unit(
    env: simpy.Environment,
    runtime_line: RuntimeLine,
    unit_record: dict,
    process_time_min: float,
    setup_time_min: float,
    variability: float,
    config: SimulationConfig,
) -> Iterable:
    """Simulate one unit entering a line slot, being processed and possibly ending after the horizon."""
    unit_record["release_time"] = env.now

    # Solicita um recurso da linha. Se todos os slots estiverem ocupados, a unidade entra na fila
    request = runtime_line.resource.request()
    unit_record["status"] = "waiting"
    yield request

    start_time = env.now
    unit_record["start_time"] = start_time
    unit_record["queue_time"] = start_time - unit_record["release_time"]
    unit_record["status"] = "in_process"
    runtime_line.started_units += 1

    # Adiciona variação ao tempo de processo para representar incerteza operacional
    sigma = max(0.05, process_time_min * min(0.40, max(0.05, variability)) * 0.25)
    sampled_process_time = max(0.05, random.normalvariate(process_time_min, sigma))
    total_processing_time = setup_time_min + sampled_process_time

    yield env.timeout(total_processing_time)

    end_time = env.now
    runtime_line.resource.release(request)
    runtime_line.busy_time += total_processing_time
    runtime_line.completed_units += 1

    # Registra os tempos finais da unidade simulada
    unit_record["end_time"] = end_time
    unit_record["setup_time"] = setup_time_min
    unit_record["process_time"] = sampled_process_time
    unit_record["total_processing_time"] = total_processing_time
    unit_record["flow_time"] = end_time - unit_record["release_time"]
    unit_record["status"] = "completed"


def release_line_plan(
    env: simpy.Environment,
    line_id: str,
    line_plan: pd.DataFrame,
    runtime_line: RuntimeLine,
    product_profiles: Dict[str, ProductProfile],
    uph_df: pd.DataFrame,
    unit_records: List[dict],
    config: SimulationConfig,
) -> Iterable:
    """Release units into a line according to the selected release policy."""
    previous_lob = None
    line_total_units = int(line_plan["planned_qty"].sum())
    default_release_interval = config.available_minutes / line_total_units if line_total_units > 0 else 0

    unit_seq = 0
    for batch in line_plan.itertuples(index=False):
        # Cada lote representa uma combinação de linha, LOB e família
        setup_time = setup_time_between_lobs(previous_lob, str(batch.LOB), config)
        process_time, uph_value, variability = get_process_parameters(
            line_id=str(batch.LINE),
            family=str(batch.FAMILY),
            lob=str(batch.LOB),
            product_profiles=product_profiles,
            uph_df=uph_df,
            config=config,
        )

        if config.release_policy == "immediate":
            release_interval = 0
        else:
            # Use the real/estimated UPH as a first approximation of release pace.
            # The minimum avoids creating all events at exactly the same time.
            release_interval = max(0.01, min(default_release_interval, 60.0 / max(1.0, uph_value)))

        for batch_unit_index in range(1, int(batch.planned_qty) + 1):
            unit_seq += 1

            # Guarda o histórico da unidade para análise posterior
            unit_record = {
                "unit_id": f"{line_id}-{unit_seq:06d}",
                "selected_date": str(batch.selected_date),
                "line_id": str(batch.LINE),
                "lob": str(batch.LOB),
                "family": str(batch.FAMILY),
                "batch_unit_index": batch_unit_index,
                "planned_qty_batch": int(batch.planned_qty),
                "status": "not_released",
                "release_time": None,
                "start_time": None,
                "end_time": None,
                "queue_time": None,
                "setup_time": 0.0,
                "process_time": None,
                "total_processing_time": None,
                "flow_time": None,
            }
            unit_records.append(unit_record)

            # Cria o processo SimPy da unidade
            env.process(
                produce_unit(
                    env=env,
                    runtime_line=runtime_line,
                    unit_record=unit_record,
                    process_time_min=process_time,
                    setup_time_min=setup_time if batch_unit_index == 1 else 0.0,
                    variability=variability,
                    config=config,
                )
            )

            if release_interval > 0:
                yield env.timeout(release_interval)

        previous_lob = str(batch.LOB)


def simulate_day(
    plan_df: pd.DataFrame,
    line_profiles: Dict[str, LineProfile],
    product_profiles: Dict[str, ProductProfile],
    uph_df: pd.DataFrame,
    config: SimulationConfig,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Run the SimPy daily simulation."""
    random.seed(config.random_seed)
    env = simpy.Environment()

    runtime_lines: Dict[str, RuntimeLine] = {}
    unit_records: List[dict] = []

    # Cria um recurso SimPy para cada linha de produção
    for line_id, line_plan in plan_df.groupby("LINE"):
        if line_id not in line_profiles:
            continue
        profile = line_profiles[line_id]
        resource = simpy.Resource(env, capacity=profile.max_wip)
        runtime = RuntimeLine(env=env, profile=profile, resource=resource)
        runtime_lines[line_id] = runtime

        # Inicia o processo de liberação das unidades daquela linha
        env.process(
            release_line_plan(
                env=env,
                line_id=line_id,
                line_plan=line_plan,
                runtime_line=runtime,
                product_profiles=product_profiles,
                uph_df=uph_df,
                unit_records=unit_records,
                config=config,
            )
        )

    # Executa a simulação até o fim do horizonte diário
    env.run(until=config.available_minutes)

    events_df = pd.DataFrame(unit_records)
    if events_df.empty:
        events_df = pd.DataFrame(columns=["unit_id", "line_id", "family", "status"])

    line_metrics = []
    for line_id, runtime in runtime_lines.items():
        line_events = events_df[events_df["line_id"] == line_id]
        planned_units = int(line_events.shape[0])
        completed_units = int((line_events["status"] == "completed").sum())
        in_process_units = int((line_events["status"] == "in_process").sum())
        waiting_units = int((line_events["status"] == "waiting").sum())
        not_released_units = int((line_events["status"] == "not_released").sum())
        effective_capacity_minutes = config.available_minutes * runtime.profile.max_wip
        utilization = runtime.busy_time / effective_capacity_minutes if effective_capacity_minutes else 0

        # Consolida métricas por linha após a simulação
        line_metrics.append(
            {
                "line_id": line_id,
                "max_wip": runtime.profile.max_wip,
                "planned_units": planned_units,
                "started_units": int(runtime.started_units),
                "completed_units": completed_units,
                "in_process_units": in_process_units,
                "waiting_units": waiting_units,
                "not_released_units": not_released_units,
                "backlog_units": planned_units - completed_units,
                "service_level": completed_units / planned_units if planned_units else 0,
                "utilization": utilization,
                "avg_queue_time": pd.to_numeric(line_events["queue_time"], errors="coerce").mean(),
                "avg_flow_time": pd.to_numeric(line_events["flow_time"], errors="coerce").mean(),
                "busy_time_total": runtime.busy_time,
            }
        )

    line_metrics_df = pd.DataFrame(line_metrics).sort_values("line_id").reset_index(drop=True)

    # Resumo geral da simulação
    summary = pd.DataFrame(
        [
            {
                "selected_date": plan_df["selected_date"].iloc[0] if not plan_df.empty else None,
                "available_minutes": config.available_minutes,
                "release_policy": config.release_policy,
                "demand_scale": config.demand_scale,
                "max_wip_per_line_limit": config.max_wip_per_line,
                "planned_units": int(line_metrics_df["planned_units"].sum()) if not line_metrics_df.empty else 0,
                "started_units": int(line_metrics_df["started_units"].sum()) if not line_metrics_df.empty else 0,
                "completed_units": int(line_metrics_df["completed_units"].sum()) if not line_metrics_df.empty else 0,
                "in_process_units": int(line_metrics_df["in_process_units"].sum()) if not line_metrics_df.empty else 0,
                "waiting_units": int(line_metrics_df["waiting_units"].sum()) if not line_metrics_df.empty else 0,
                "not_released_units": int(line_metrics_df["not_released_units"].sum()) if not line_metrics_df.empty else 0,
                "service_level": (
                    line_metrics_df["completed_units"].sum() / line_metrics_df["planned_units"].sum()
                    if not line_metrics_df.empty and line_metrics_df["planned_units"].sum() > 0
                    else 0
                ),
                "avg_utilization": float(line_metrics_df["utilization"].mean()) if not line_metrics_df.empty else 0,
            }
        ]
    )
    return events_df, line_metrics_df, summary


def plot_top_products(product_df: pd.DataFrame, output_dir: Path) -> None:
    """Plot Pareto-like top product/family volumes."""
    df = product_df.sort_values("total_qty", ascending=False).head(20)
    plt.figure(figsize=(14, 6))
    plt.bar(df["family"], df["total_qty"])
    plt.title("Top 20 famílias por volume real produzido")
    plt.xlabel("Família")
    plt.ylabel("Quantidade")
    plt.xticks(rotation=60, ha="right")
    plt.tight_layout()
    plt.savefig(output_dir / "top_20_familias_volume_real.png", dpi=120)
    plt.close()


def plot_line_service(line_metrics_df: pd.DataFrame, output_dir: Path) -> None:
    """Plot completed vs backlog by line."""
    if line_metrics_df.empty:
        return
    df = line_metrics_df.sort_values("planned_units", ascending=False)
    plt.figure(figsize=(14, 6))
    plt.bar(df["line_id"], df["completed_units"], label="Concluídas")
    plt.bar(df["line_id"], df["backlog_units"], bottom=df["completed_units"], label="Backlog")
    plt.title("Unidades concluídas x backlog por linha")
    plt.xlabel("Linha")
    plt.ylabel("Unidades")
    plt.legend()
    plt.tight_layout()
    plt.savefig(output_dir / "concluidas_backlog_por_linha.png", dpi=120)
    plt.close()


def save_outputs(
    production_df: pd.DataFrame,
    uph_df: pd.DataFrame,
    product_profiles: List[ProductProfile],
    line_profiles: Dict[str, LineProfile],
    plan_df: pd.DataFrame,
    events_df: pd.DataFrame,
    line_metrics_df: pd.DataFrame,
    summary_df: pd.DataFrame,
    config: SimulationConfig,
) -> None:
    """Save CSV, JSON and chart outputs."""
    config.output_dir.mkdir(parents=True, exist_ok=True)

    product_df = pd.DataFrame([asdict(p) for p in product_profiles])
    line_df = pd.DataFrame([asdict(p) for p in line_profiles.values()]).sort_values("line_id")

    # Salva bases limpas, perfis calculados, plano diário, eventos e métricas
    production_df.to_csv(config.output_dir / "01_real_hourly_production_clean.csv", index=False, encoding="utf-8-sig")
    uph_df.to_csv(config.output_dir / "02_real_uph_clean.csv", index=False, encoding="utf-8-sig")
    product_df.to_csv(config.output_dir / "03_product_profiles_real.csv", index=False, encoding="utf-8-sig")
    line_df.to_csv(config.output_dir / "04_line_profiles_real.csv", index=False, encoding="utf-8-sig")
    plan_df.to_csv(config.output_dir / "05_daily_plan_real.csv", index=False, encoding="utf-8-sig")
    events_df.to_csv(config.output_dir / "06_events_simpy_v3.csv", index=False, encoding="utf-8-sig")
    line_metrics_df.to_csv(config.output_dir / "07_line_metrics_v3.csv", index=False, encoding="utf-8-sig")
    summary_df.to_csv(config.output_dir / "08_summary_v3.csv", index=False, encoding="utf-8-sig")

    # Salva também os parâmetros usados para permitir rastreabilidade da simulação
    config_dict = asdict(config)
    config_dict["output_dir"] = str(config.output_dir)
    with open(config.output_dir / "parameters_v3.json", "w", encoding="utf-8") as file:
        json.dump(config_dict, file, ensure_ascii=False, indent=2)

    plot_top_products(product_df, config.output_dir)
    plot_line_service(line_metrics_df, config.output_dir)


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description="PoC v3 SimPy simulation using real Excel production data.")
    parser.add_argument("--excel-path", type=Path, default=Path("dados_MBE_R&D_Fact_Model_rev1.xlsx"), help="Path to the Excel file with real data.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Directory where outputs will be saved.")
    parser.add_argument("--date", type=str, default=None, help="Real production date to simulate, format YYYY-MM-DD. Default: latest available date.")
    parser.add_argument("--demand-scale", type=float, default=1.0, help="Multiplier applied to the real selected date demand.")
    parser.add_argument("--shifts-per-day", type=int, default=2, help="Number of shifts in the simulated day.")
    parser.add_argument("--hours-per-shift", type=int, default=8, help="Hours per shift.")
    parser.add_argument("--max-wip-per-line", type=int, default=4, help="Maximum concurrent units allowed per line.")
    parser.add_argument("--operators-per-concurrent-unit", type=float, default=8.0, help="Heuristic used to estimate WIP capacity from HC.")
    parser.add_argument("--release-policy", choices=["spread", "immediate"], default="spread", help="How units are released into each line.")
    return parser.parse_args()


def main() -> None:
    """Run the v3 PoC end to end."""
    args = parse_args()
    config = SimulationConfig(
        output_dir=args.output_dir,
        shifts_per_day=args.shifts_per_day,
        hours_per_shift=args.hours_per_shift,
        demand_scale=args.demand_scale,
        max_wip_per_line=args.max_wip_per_line,
        operators_per_concurrent_unit=args.operators_per_concurrent_unit,
        release_policy=args.release_policy,
    )

    # Fluxo principal: leitura dos dados, criação dos perfis, plano diário, simulação e saída
    production_df = read_real_hourly_production(args.excel_path)
    uph_df = read_uph_table(args.excel_path)
    product_profiles = build_product_profiles(production_df, uph_df, config)
    line_profiles = build_line_profiles(production_df, uph_df, config)
    selected_date = select_simulation_date(production_df, args.date)
    plan_df = build_daily_plan(production_df, selected_date, config)

    product_profiles_by_family = {profile.family: profile for profile in product_profiles}
    events_df, line_metrics_df, summary_df = simulate_day(
        plan_df=plan_df,
        line_profiles=line_profiles,
        product_profiles=product_profiles_by_family,
        uph_df=uph_df,
        config=config,
    )

    save_outputs(
        production_df=production_df,
        uph_df=uph_df,
        product_profiles=product_profiles,
        line_profiles=line_profiles,
        plan_df=plan_df,
        events_df=events_df,
        line_metrics_df=line_metrics_df,
        summary_df=summary_df,
        config=config,
    )

    print("PoC v3 completed successfully.")
    print(f"Excel: {args.excel_path}")
    print(f"Selected date: {selected_date}")
    print(f"Outputs: {config.output_dir}")
    print(summary_df.to_string(index=False))


if __name__ == "__main__":
    main()