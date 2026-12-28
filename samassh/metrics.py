from __future__ import annotations


def _delta(current: float, previous: float) -> float:
    return max(0.0, current - previous)


def derive_metrics(previous: dict | None, current: dict) -> dict:
    """Turn two cumulative /proc snapshots into current percentages and per-process rates."""
    processes = []
    total_cpu_delta = 0.0
    elapsed = 0.0
    previous_processes: dict[int, dict] = {}

    if previous:
        elapsed = current["ts"] - previous["ts"]
        total_cpu_delta = _delta(current["cpu"]["total"], previous["cpu"]["total"])
        previous_processes = {proc["pid"]: proc for proc in previous.get("processes", [])}

    for process in current.get("processes", []):
        old = previous_processes.get(process["pid"])
        if elapsed > 0 and total_cpu_delta > 0 and old:
            cpu_delta = _delta(process["ticks"], old["ticks"])
            read_rate = _delta(process["read_bytes"], old["read_bytes"]) / elapsed
            write_rate = _delta(process["write_bytes"], old["write_bytes"]) / elapsed
            cpu_percent = min(100.0, cpu_delta / total_cpu_delta * 100.0)
        else:
            cpu_percent = 0.0
            read_rate = 0.0
            write_rate = 0.0
        processes.append({
            "pid": process["pid"],
            "name": process.get("name") or "?",
            "cmdline": process.get("cmdline") or "",
            "cpu_percent": cpu_percent,
            "rss": process.get("rss", 0),
            "read_rate": read_rate,
            "write_rate": write_rate,
        })
    processes.sort(key=lambda row: (row["write_rate"], row["cpu_percent"], row["rss"]), reverse=True)

    memory = current.get("memory", {})
    mem_total = memory.get("total", 0)
    mem_available = memory.get("available", 0)
    used_memory = max(0, mem_total - mem_available)

    disk = current.get("disk", {})
    disk_total = disk.get("total", 0)
    disk_free = disk.get("free", 0)
    used_disk = max(0, disk_total - disk_free)

    result = {
        "cpu_percent": None,
        "cpu_total_delta": total_cpu_delta,
        "memory_total": mem_total,
        "memory_used": used_memory,
        "memory_percent": used_memory / mem_total * 100.0 if mem_total else 0.0,
        "disk_total": disk_total,
        "disk_free": disk_free,
        "disk_percent": used_disk / disk_total * 100.0 if disk_total else 0.0,
        "disk_read_rate": 0.0,
        "disk_write_rate": 0.0,
        "net_rx_rate": 0.0,
        "net_tx_rate": 0.0,
        "processes": processes,
    }
    if previous and elapsed > 0 and total_cpu_delta > 0:
        idle_delta = _delta(current["cpu"]["idle"], previous["cpu"]["idle"])
        result["cpu_percent"] = max(0.0, min(100.0, (1.0 - idle_delta / total_cpu_delta) * 100.0))
        result["disk_read_rate"] = _delta(current["disk_io"]["read"], previous["disk_io"]["read"]) / elapsed
        result["disk_write_rate"] = _delta(current["disk_io"]["write"], previous["disk_io"]["write"]) / elapsed
        result["net_rx_rate"] = _delta(current["network"]["rx"], previous["network"]["rx"]) / elapsed
        result["net_tx_rate"] = _delta(current["network"]["tx"], previous["network"]["tx"]) / elapsed
    return result
