import argparse
import json
import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.transforms import ScaledTranslation

sys.path.insert(0, str(Path(__file__).parent))
from analyze_stats import execution_and_idle_sets, filter_total_usage
from utils.stats_utils import parse_cpu_percent, parse_memory_kib_to_mib

# =====================================================
# Configuration
# =====================================================

ENVIRONMENT_LABELS = {"rust": "Rust", "wasm": "WASM"}

# The charts generated for the selected algorithm/environment pair.
CHART_VARIANTS = [
    {
        "suffix": "cpu",
        "title": "CPU Usage",
        "memory": False,
        "boundaries": False,
    },
    {
        "suffix": "cpu_memory",
        "title": "CPU & Memory Usage",
        "memory": True,
        "boundaries": False,
    },
    {
        "suffix": "cpu_boundaries",
        "title": "CPU & Execution/Idle Boundaries",
        "memory": False,
        "boundaries": True,
    },
    {
        "suffix": "cpu_memory_boundaries",
        "title": "CPU, Memory & Execution/Idle Boundaries",
        "memory": True,
        "boundaries": True,
    },
]

# Visual style of the boundary lines. When the end of idle and the start of
# execution land on the same sample, the two lines are pushed apart
# horizontally (by BOUNDARY_OFFSET_PT points each, in opposite directions) and
# use different colors/line styles, so both stay visible.
BOUNDARY_OFFSET_PT = 1.5
BOUNDARY_STYLES = {
    "idle": {
        "label": "Idle start/end",
        "color": "tab:green",
        "linestyle": "--",
        "direction": -1,  # shifted to the left
    },
    "execution": {
        "label": "Execution start/end",
        "color": "tab:red",
        "linestyle": "-",
        "direction": 0,  # shifted to the right
    },
}

# =====================================================
# Input / output
# =====================================================

parser = argparse.ArgumentParser(
    description=(
        "Generate resource usage charts for ONE algorithm in ONE environment "
        "from a stats JSON file."
    ),
    epilog="Example: python3 scripts/generate_chart.py stats.json -a mandelbrot -e wasm",
)
parser.add_argument("json_file", help="path to the stats JSON file")
parser.add_argument(
    "-a",
    "--algorithm",
    required=True,
    help="algorithm to chart (must exist in the JSON file)",
)
parser.add_argument(
    "-e",
    "--environment",
    required=True,
    type=str.lower,
    choices=list(ENVIRONMENT_LABELS),
    help="environment to chart",
)
args = parser.parse_args()

json_file = args.json_file
selected_algorithm = args.algorithm
selected_environment = args.environment

with open(json_file, "r") as f:
    data = json.load(f)

# =====================================================
# Selection
# =====================================================

available_algorithms = [entry["algorithm"] for entry in data]
selected_entry = next(
    (entry for entry in data if entry["algorithm"] == selected_algorithm), None
)
if selected_entry is None:
    parser.error(
        f"algorithm '{selected_algorithm}' not found in {json_file}. "
        f"Available algorithms: {available_algorithms}"
    )

if selected_environment not in selected_entry:
    available_environments = [env for env in ENVIRONMENT_LABELS if env in selected_entry]
    parser.error(
        f"environment '{selected_environment}' not found for algorithm "
        f"'{selected_algorithm}' in {json_file}. "
        f"Available environments: {available_environments}"
    )

file_stem = Path(json_file).stem
output_dir = Path(f"charts/{file_stem}/total/")
output_dir.mkdir(parents=True, exist_ok=True)

# =====================================================
# Resource Usage
# =====================================================


def draw_boundaries(ax, indices, seconds, style):
    """Draws vertical lines at the first and last sample of a set of indices.

    Each line is shifted a few points sideways (see BOUNDARY_OFFSET_PT) so that
    lines from different sets remain visible when they share the same position.

    Returns the line to be used in the legend, or None if the set is empty.
    """
    if not indices:
        return None

    shift = ScaledTranslation(
        style["direction"] * BOUNDARY_OFFSET_PT / 72,
        0,
        ax.figure.dpi_scale_trans,
    )
    positions = sorted({seconds[indices[0]], seconds[indices[-1]]})

    lines = []
    for position in positions:
        line = ax.axvline(
            position,
            color=style["color"],
            linestyle=style["linestyle"],
            linewidth=1.5,
        )
        line.set_transform(line.get_transform() + shift)
        lines.append(line)

    lines[0].set_label(style["label"])
    return lines[0]


def draw_chart(
    algorithm,
    runtime_label,
    runtime_key,
    variant,
    seconds,
    cpu,
    memory,
    execution,
    idle,
    output_dir,
):
    fig, ax_cpu = plt.subplots(figsize=(12, 5))

    lines = ax_cpu.plot(seconds, cpu, label="CPU", color="tab:blue")
    ax_cpu.set_xlabel("Seconds")
    ax_cpu.set_ylabel("CPU (%)")
    ax_cpu.tick_params(axis="y")
    ax_cpu.grid(True)

    # Boundaries go on the top-most axis so the lines stay visible over the data.
    top_ax = ax_cpu

    if variant["memory"]:
        ax_mem = ax_cpu.twinx()
        lines += ax_mem.plot(seconds, memory, label="Memory", color="tab:orange")
        ax_mem.set_ylabel("Memory (MiB)")
        ax_mem.tick_params(axis="y")
        top_ax = ax_mem

    if variant["boundaries"]:
        for kind, indices in (("idle", idle), ("execution", execution)):
            boundary_line = draw_boundaries(top_ax, indices, seconds, BOUNDARY_STYLES[kind])
            if boundary_line is not None:
                lines.append(boundary_line)

    labels = [line.get_label() for line in lines]
    ax_cpu.legend(lines, labels, loc="upper left", bbox_to_anchor=(1.05, 1))

    plt.title(f"{algorithm} - {variant['title']} ({runtime_label})")
    fig.tight_layout()
    plt.savefig(
        output_dir / f"{algorithm}_{runtime_key}_{variant['suffix']}.png",
        bbox_inches="tight",
    )
    plt.close(fig)


def plot_resource_usage(algorithm, runtime_label, runtime_key, usage, output_dir):
    """Generates every chart in CHART_VARIANTS. Returns how many were saved."""
    if not usage:
        return 0

    start_timestamp = usage[0]["timestamp"]
    seconds = [sample["timestamp"] - start_timestamp for sample in usage]
    cpu = [parse_cpu_percent(sample["cpu"]) for sample in usage]
    memory = [parse_memory_kib_to_mib(sample["memory"]) for sample in usage]

    try:
        execution, idle = execution_and_idle_sets(usage)
    except ValueError as error:
        print(f"Warning: {algorithm} ({runtime_label}): {error}; boundaries not drawn")
        execution, idle = [], []

    for variant in CHART_VARIANTS:
        draw_chart(
            algorithm,
            runtime_label,
            runtime_key,
            variant,
            seconds,
            cpu,
            memory,
            execution,
            idle,
            output_dir,
        )
    return len(CHART_VARIANTS)


usage = filter_total_usage(selected_entry[selected_environment]["resource_usage"])
chart_count = plot_resource_usage(
    selected_algorithm,
    ENVIRONMENT_LABELS[selected_environment],
    selected_environment,
    usage,
    output_dir,
)

if chart_count == 0:
    print(
        f"Warning: no resource usage samples for {selected_algorithm} "
        f"({ENVIRONMENT_LABELS[selected_environment]}); no charts generated"
    )

print(f"{chart_count} charts saved to: {output_dir.resolve()}")