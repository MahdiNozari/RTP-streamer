import subprocess
import sys

DEV = "lo"

SCENARIOS = {
    "clean":     None,
    "delay50":   "delay 50ms",
    "delay100":  "delay 100ms",
    "delay200":  "delay 200ms",
    "jitter10":  "delay 100ms 10ms",
    "jitter30":  "delay 100ms 30ms",
    "jitter50":  "delay 100ms 50ms",
    "loss1":     "loss 1%",
    "loss2":     "loss 2%",
    "loss5":     "loss 5%",
    "rate1":     "rate 1mbit",
    "rate2":     "rate 2mbit",
    "rate5":     "rate 5mbit",
}


def run(cmd, check=True):
    return subprocess.run(["sudo", "-n"] + cmd, check=check,
                          capture_output=True, text=True)


def clear():
    run(["tc", "qdisc", "del", "dev", DEV, "root"], check=False)


def apply(name):
    clear()
    rule = SCENARIOS[name]
    if rule is None:
        print("clean: no netem rule")
        return
    run(["tc", "qdisc", "add", "dev", DEV, "root", "netem"] + rule.split())
    print(f"applied '{name}': netem {rule}")


def show():
    print(run(["tc", "qdisc", "show", "dev", DEV]).stdout)


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print("usage: python netem.py <scenario|clear|show>")
        print("scenarios:", ", ".join(SCENARIOS))
        return 0

    command = sys.argv[1]
    if command == "clear":
        clear()
        print("netem cleared")
    elif command == "show":
        show()
    elif command in SCENARIOS:
        apply(command)
    else:
        print(f"unknown scenario: {command}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())