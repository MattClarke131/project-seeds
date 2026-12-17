# anki-test

A throwaway Anki sync server holding fake cards, for testing [anki-mcp](../anki/anki-mcp/README.md) before it touches real cards.

- **Not managed by Flux:** apply it to test, delete it after.
- **Login:** `alice:not-a-secret`, committed on purpose. It guards fake cards only.
- **State:** an `emptyDir`. Deleting the pod deletes the cards.
- **Network policy:** only anki-mcp may connect. `kubectl port-forward` bypasses policy, which seeding uses.

## Use

1. Apply it and wait for the pod:
   ```sh
   kubectl apply -k services/anki-test
   kubectl -n anki-test rollout status deploy/anki-sync-server
   ```
2. Seed fake cards from `images/anki-mcp`. The script only accepts a localhost endpoint:
   ```sh
   kubectl -n anki-test port-forward svc/anki-sync-server 18080:8080 &
   cd images/anki-mcp
   ANKI_SYNC_ENDPOINT=http://127.0.0.1:18080/ ANKI_SYNC_USER=alice:not-a-secret uv run scripts/seed_test_server.py
   kill %1
   ```
   It adds `Test`, `Test::Capitals` and `Test::Spanish`.
3. Test anki-mcp.
4. Delete it:
   ```sh
   kubectl delete -k services/anki-test
   ```
