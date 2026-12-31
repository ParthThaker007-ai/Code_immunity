def remove_faulty(machines):
    for name, status in machines.items():
        if status == "faulty":
            del machines[name]
    return machines

print(remove_faulty({"pump": "ok", "motor": "faulty", "fan": "ok"}))
