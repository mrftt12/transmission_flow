<div align="center">
<img width="1200" height="475" alt="GHBanner" src="https://ai.google.dev/static/site-assets/images/share-ais-513315318.png" />
</div>

# Run and deploy your AI Studio app

This contains everything you need to run your app locally.

View your app in AI Studio: https://ai.studio/apps/ffda2397-f363-4eea-b9ec-c2b3900d39f9

## Run Locally

**Prerequisites:** Node.js 22 or newer

Start with the workflow guide: [HELP.md](HELP.md)


1. Install dependencies:
   `npm install`
2. Set the `GEMINI_API_KEY` in [.env.local](.env.local) to your Gemini API key
3. Run the app:
   `npm run dev`

## Mobile apps

The iOS and Android apps use Capacitor 8 and share the Angular UI in this
repository. The mobile build is client-only; it writes a root `index.html` to
`dist/app/browser` before Capacitor copies the web bundle into each native app.

Native prerequisites:

- iOS: macOS with Xcode 26 or newer and the Xcode command-line tools selected.
- Android: Android Studio 2025.2.1 or newer with Android SDK 36. Use Android
  Studio's bundled JDK when running Gradle.

Build the UI and sync both native projects:

```sh
npm run cap:sync
```

Platform-specific sync commands are `npm run cap:sync:ios` and
`npm run cap:sync:android`. Open the generated native projects with
`npm run cap:open:ios` or `npm run cap:open:android`.
