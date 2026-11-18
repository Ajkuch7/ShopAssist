from app.agent.graph import reset_session, run_turn
reset_session("debug")
for message in ("hello", "order 1002", "changed my mind"):
    print(message, run_turn(message, "debug", 1))
