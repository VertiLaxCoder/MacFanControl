"""Emergency fan reset.

Run elevated:
    py -3 emergency_reset.py

This bypasses the UI and writes known-safe fan values through the Crystal
AppleSMC driver interface. It is intentionally conservative.
"""

from __future__ import annotations

from smc import SMC, SMCError, encode_fpe2


SAFE_RPM = 2500.0
FANS = range(2)


def main() -> None:
    with SMC() as smc:
        print(f"opened backend: {smc.backend}")
        payload = encode_fpe2(SAFE_RPM)
        for idx in FANS:
            print(f"fan {idx}: setting safe minimum/target {SAFE_RPM:.0f} RPM")
            # Set a safe floor first, then target, then return mode to Auto.
            # The floor remains safe even if Auto mode ignores the target.
            smc.write_raw(f"F{idx}Mn", payload)
            try:
                smc.write_raw(f"F{idx}Tg", payload)
            except SMCError as e:
                print(f"fan {idx}: target write ignored: {e}")
            try:
                smc.write_raw(f"F{idx}Md", b"\x00")
            except SMCError as e:
                print(f"fan {idx}: mode write ignored: {e}")
            print(
                f"fan {idx}: actual={smc.read(f'F{idx}Ac'):.0f} "
                f"min={smc.read(f'F{idx}Mn'):.0f} "
                f"target={smc.read(f'F{idx}Tg'):.0f}"
            )
        print("done. If fans do not recover within 10 seconds, reboot.")


if __name__ == "__main__":
    main()
