# Mobile E2E Flows (Maestro)

Android-first UI E2E flows for **Joddi Lite** (`com.joddi.lite`), complementing the Jest + React Native Testing Library suite in `mobile/__tests__/`.

## Prerequisites

1. Start Postgres, Redis, the FastAPI backend (`make dev-backend`), and seed demo users (`make seed`).
2. Boot an Android Emulator (with `adb reverse tcp:8000 tcp:8000` if targeting `localhost:8000`) and launch the Expo Android dev/preview build (`make android:mobile` or `EXPO_PUBLIC_API_URL=http://10.0.2.2:8000`).
3. Install [Maestro CLI](https://maestro.mobile.dev/).

## Run Flows

```bash
make test-mobile-e2e
# or directly:
maestro test mobile/.maestro
```
