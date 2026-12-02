import time
import asyncio
from fastapi import WebSocket

from brain import brain_service
from .feeds import fetch_live_quote, fetch_gold_data, fetch_usd_news, fetch_order_flow
from .payload import build_full_payload_sync

TICK_INTERVAL_SEC = 1.2          # ផ្ញើតម្លៃផ្ទាល់រៀងរាល់ 1.2s (មិនជាប់គាំងដោយសារ AI)
FULL_SNAPSHOT_INTERVAL_SEC = 9.0 # គណនា Full AI រៀងរាល់ 9s (សន្សំ CPU/RAM លើ Render Free)
PING_EVERY_TICKS = 12            # ផ្ញើ Ping រៀងរាល់ ~14s ការពារ Proxy/NAT ផ្តាច់ WebSocket


class ConnectionManager:
    """គ្រប់គ្រងការតភ្ជាប់ WebSocket ដោយមាន Timeout Tolerance ការពារការផ្តាច់ក្លែងក្លាយ"""

    def __init__(self):
        self.clients: dict[WebSocket, str] = {}
        self._fail_counts: dict[WebSocket, int] = {}
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket, interval: str):
        await ws.accept()
        async with self._lock:
            self.clients[ws] = interval
            self._fail_counts[ws] = 0

    async def disconnect(self, ws: WebSocket):
        async with self._lock:
            self.clients.pop(ws, None)
            self._fail_counts.pop(ws, None)

    async def snapshot(self) -> list[tuple[WebSocket, str]]:
        async with self._lock:
            return list(self.clients.items())

    async def count(self) -> int:
        async with self._lock:
            return len(self.clients)

    async def safe_send(self, ws: WebSocket, payload: dict, timeout: float = 4.5) -> bool:
        try:
            await asyncio.wait_for(ws.send_json(payload), timeout=timeout)
            async with self._lock:
                if ws in self._fail_counts:
                    self._fail_counts[ws] = 0
            return True
        except asyncio.TimeoutError:
            # អត់ធ្មត់ Timeout ១ ដង សម្រាប់ទូរស័ព្ទ 4G ដែលរអាក់រអួលមួយភ្លែត (ខក ២ ដងជាប់គ្នាទើបផ្តាច់)
            should_drop = False
            async with self._lock:
                cnt = self._fail_counts.get(ws, 0) + 1
                self._fail_counts[ws] = cnt
                if cnt >= 2:
                    self.clients.pop(ws, None)
                    self._fail_counts.pop(ws, None)
                    should_drop = True
            return not should_drop
        except Exception:
            await self.disconnect(ws)
            return False

    async def broadcast_many(self, pairs: list[tuple[WebSocket, dict]], timeout: float = 4.5):
        if not pairs:
            return
        await asyncio.gather(
            *(self.safe_send(ws, payload, timeout=timeout) for ws, payload in pairs),
            return_exceptions=True,
        )


manager = ConnectionManager()


def warmup_caches():
    try:
        fetch_live_quote()
        fetch_gold_data("15m")
        fetch_gold_data("1h")
        fetch_usd_news()
        fetch_order_flow()
        brain_service._get_external_context_fast()
        print("[WARMUP] Core gold, Order Flow, News & Macro feeds pre-warmed (V15 Quant)")
    except Exception as e:
        print(f"[WARMUP] skipped: {e}")


async def _tick_and_ping_loop():
    """Loop ទី ១ (ល្បឿនលឿន): ផ្សាយតម្លៃ Forex ផ្ទាល់ និង Keepalive Ping ដោយមិនជាប់គាំងពី AI"""
    tick_cycle = 0
    while True:
        try:
            await asyncio.sleep(TICK_INTERVAL_SEC)
            if await manager.count() == 0:
                continue

            tick_cycle += 1
            clients = await manager.snapshot()
            if not clients:
                continue

            try:
                quote = await asyncio.wait_for(asyncio.to_thread(fetch_live_quote), timeout=3.5)
            except Exception:
                quote = None

            if quote and quote.get("price"):
                tick_msg = {
                    "type": "tick",
                    "price": quote["price"],
                    "bid": quote["bid"],
                    "ask": quote["ask"],
                    "spread": quote["spread"],
                    "is_forex": bool(quote.get("is_forex")),
                    "ts": int(time.time()),
                }
                await manager.broadcast_many([(ws, tick_msg) for ws, _ in clients], timeout=3.5)

            if tick_cycle % PING_EVERY_TICKS == 0:
                ping_msg = {"type": "ping", "ts": int(time.time())}
                await manager.broadcast_many([(ws, ping_msg) for ws, _ in clients], timeout=3.0)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[TICK_LOOP] recovered from error: {e}")
            await asyncio.sleep(1.5)


async def _full_snapshot_loop():
    """Loop ទី ២ (ផ្ទៃខាងក្រោយ): គណនា Full AI Snapshot ម្ដងមួយ TF ដើម្បីកុំឱ្យស្ទះ CPU/GIL លើ Render Free"""
    await asyncio.sleep(3.5)
    while True:
        loop_start = time.monotonic()
        try:
            if await manager.count() > 0:
                clients = await manager.snapshot()
                unique_tfs = list({tf for _, tf in clients})

                for tf in unique_tfs:
                    try:
                        res = await asyncio.wait_for(
                            asyncio.to_thread(build_full_payload_sync, tf, True),
                            timeout=14.0,
                        )
                    except Exception as e:
                        print(f"[FULL_LOOP] {tf} timeout/error: {e}")
                        res = None

                    if isinstance(res, dict):
                        cur_clients = await manager.snapshot()
                        pairs = [(ws, res) for ws, c_tf in cur_clients if c_tf == tf]
                        if pairs:
                            await manager.broadcast_many(pairs, timeout=4.5)

                    # ទុកចន្លោះឱ្យ Event Loop ឆ្លើយតប /health និង WebSocket Ticks ភ្លាមៗ
                    await asyncio.sleep(0.08)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[FULL_LOOP] recovered from error: {e}")

        elapsed = time.monotonic() - loop_start
        sleep_rem = max(2.5, FULL_SNAPSHOT_INTERVAL_SEC - elapsed)
        await asyncio.sleep(sleep_rem)


async def broadcast_loop():
    """រត់ Tick Loop និង Full AI Snapshot Loop ដំណាលគ្នាដោយឯករាជ្យ"""
    await asyncio.gather(
        _tick_and_ping_loop(),
        _full_snapshot_loop(),
    )