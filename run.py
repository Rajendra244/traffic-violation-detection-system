"""Start the application:  python run.py"""
import argparse

from tvs import create_app

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Traffic Violation Detection System")
    parser.add_argument("--host", default="127.0.0.1",
                        help="use 0.0.0.0 to allow other computers on your network")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    app = create_app()
    print(f"\n  Open http://127.0.0.1:{args.port} in your browser. Press Ctrl+C to stop.\n")
    # The reloader stays off: it would start every background worker twice.
    app.run(host=args.host, port=args.port, threaded=True, debug=False, use_reloader=False)
