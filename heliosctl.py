from __future__ import annotations

import argparse
import json
import os
import uuid

from helios_client import HeliosClient


def main() -> int:
    parser = argparse.ArgumentParser(prog='heliosctl', description='Minimal Helios client for service checks and chat.')
    parser.add_argument('--agent-url', default=os.environ.get('GNOME_AI_SYSTEM_AGENT_URL', 'http://127.0.0.1:8712'))
    parser.add_argument('--indexer-url', default=os.environ.get('GNOME_AI_INDEXER_URL', 'http://127.0.0.1:8713'))
    sub = parser.add_subparsers(dest='command', required=True)

    sub.add_parser('status', help='Show agent/indexer readiness')

    chat = sub.add_parser('chat', help='Send one message and print the response')
    chat.add_argument('message')
    chat.add_argument('--session-id', default=None)
    chat.add_argument('--debug-rag', action='store_true')
    chat.add_argument('--use-rag', action='store_true')

    args = parser.parse_args()
    client = HeliosClient(args.agent_url, args.indexer_url)

    if args.command == 'status':
        state = client.fetch_service_state()
        print(json.dumps({
            'agent_ready': state.agent_ready,
            'indexer_ready': state.indexer_ready,
            'allowed_paths': state.allowed_paths,
            'agent_error': state.agent_error,
            'indexer_error': state.indexer_error,
        }, indent=2))
        return 0

    if args.command == 'chat':
        session_id = args.session_id or str(uuid.uuid4())
        client.connect_assistant(session_id=session_id)
        payload = {
            'message': args.message,
            'session_id': session_id,
            'use_rag': bool(args.use_rag),
            'debug_rag': bool(args.debug_rag),
            'indexer_url': args.indexer_url,
        }
        for ev in client.stream_chat(payload):
            if ev.event == 'delta':
                print(ev.data.get('delta', ''), end='', flush=True)
            elif ev.event == 'error':
                print(f"\nERROR: {ev.data.get('error') or ev.data.get('raw')}")
        print()
        return 0

    return 1


if __name__ == '__main__':
    raise SystemExit(main())
