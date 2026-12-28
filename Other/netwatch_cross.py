def _cross_platform_poll(self):
    import socket
    try:
        import psutil as _ps
    except ImportError:
        _ps = None

    ip_addr = "127.0.0.1"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip_addr = s.getsockname()[0]
        s.close()
    except Exception:
        pass

    listening, established, top_proc = [], 0, "N/A"
    if _ps:
        try:
            for c in _ps.net_connections(kind="inet"):
                if c.status == "LISTEN" and c.laddr:
                    listening.append(f"{c.laddr.ip}:{c.laddr.port}")
                elif c.status == "ESTABLISHED":
                    established += 1
        except Exception:
            pass
        try:
            procs = []
            for pr in _ps.process_iter(["name", "memory_info"]):
                rss = (pr.info["memory_info"].rss if pr.info.get("memory_info") else 0) / (1024 * 1024)
                procs.append((rss, pr.info.get("name") or ""))
            if procs:
                top_rss, top_name = max(procs)
                top_proc = f"{top_name} ({top_rss:.0f}M)"
        except Exception:
            pass

    self.cache = {
        "ip_addr": ip_addr,
        "listening_ports": sorted(set(listening)),
        "established_count": established,
        "incoming_count": 0,
        "ssh_sessions": [],
        "neighbors": [],
        "vscode_procs": 0,
        "vscode_ram_mb": 0,
        "dev_procs": 0,
        "top_proc": top_proc,
    }
    return self.cache, []
