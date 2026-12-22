# House ads: integration spec for the games (Template module)

Goal: when the ad network has no ad, show our own ad for another Dino game instead of an empty "try again", so the player still gets a reward and our other games get installs. Paid ads are always tried first.

Catalog URL (constant, overridable from Remote Config `house_ads_url`):
`https://dinologicgames.github.io/house-ads/ads.json`. Format and selection rule: [README](../README.md). `ads.json` is the source of truth. `tools/validate.py` implements the same selection rule, so keep them in sync.

## 1. Module `HouseAds` (Assets/Template/Scripts/Core/Ads/HouseAds/)

- **HouseAdsCatalogLoader**
  - On app start, in the background, after Remote Config: download `ads.json` with UnityWebRequest (timeout 10 s, never blocks the game).
  - Save the JSON to `Application.persistentDataPath/house_ads/ads.json`. On failure, use the last saved copy. If there is no copy, there are no house ads; never bundle a fallback catalog.
  - Download only the images of ads that this game is allowed to show, into the same folder. The cache key is the relative path, because file names are versioned (`banner_v2.jpg`). Delete cached images that the catalog no longer references.
  - Refresh at most once every 6 h, also on resume.
- **HouseAdsSelector**
  - Implements the selection rule from the README, using this game's package (`Application.identifier`) and its audience. The audience comes from `projects[pkg].audience`. Fallback is a hard-coded per-game constant in AdsConfig: `kids` for LC/TS/BB/SAR, `teen` for Hexoris.
  - Only ads whose images are already cached are eligible.
  - Weighted random choice. Do not repeat the last shown ad if another one is eligible.
  - `hide_installed_games`: use PackageManager via AndroidJavaObject (`getPackageInfo`). This needs `<queries><package android:name="..."/></queries>` in AndroidManifest for every Dino package (all 5, plus future ones added there).
  - `projects[pkg].house_ads == false` disables house ads in this game.
- **HouseAdView** (prefab, built through the project's usual UI pipeline)
  - Full-screen and opaque: the game must not be visible. Background: the same banner blurred, 55 % brightness. The sharp banner on top, as large as fits (landscape, and portrait for Hexoris). Bottom strip: icon with rounded corners (20 %), title, text, Google Play badge.
  - A small **"AD"** label in a corner: it must be clearly an ad, not game content.
  - The ✕ close button (top right, below the Android status bar, outside the banner):
    - **interstitial:** no timer and no text. After `settings.interstitial_close_after_sec` (default 2) the ✕ fades in; it is not tappable before that.
    - **rewarded:** "Reward in N" counts down from `settings.rewarded_close_after_sec` (default 5), in English, not localized. Then it is replaced by the ✕.
    - A missing or negative value means the default. Kids games clamp both to at most 5 s.
  - No fake close buttons, no tap-anywhere-to-install. Only the CTA button and the banner open the store; Families forbids designs that cause inadvertent clicks.
  - Pause the game and audio while it is shown (reuse PauseService.HoldForAd).
- **Store opening**
  - Open `market://details?id=<game>&referrer=utm_source%3D<this_game_short>%26utm_medium%3Dhouse_ad%26utm_campaign%3D<ad_id>`.
  - Fall back to `https://play.google.com/store/apps/details?id=...` with the same referrer.
  - No ParentalGate: Google does not require one.

## 2. Hook into AdsManager

- **Rewarded:** count consecutive failed attempts (no fill or load failed) for the current reward request.
  - On attempts 1 … N-1 (`rewarded_failed_attempts_before_house_ad`, default 2), show the usual "no ad, try again" (NoRewardPopup).
  - On attempt N, if an eligible house ad exists, show HouseAdView. When it is closed after the countdown, or the CTA is tapped, **grant the reward**, then reset the counter. If no house ad is eligible, keep the current behavior.
- **Interstitial:** when the interstitial is due by the normal rules (AdsConfig/Remote Config: first win, cooldown) but the network has no ad:
  - show a house ad only if `interstitial_house_min_interval_sec` has passed since the last house interstitial and `max_house_ads_per_session` is not reached;
  - house ads also count toward the normal interstitial cooldown;
  - the kids rules stay: never at app launch, never during gameplay.
- Never show a house ad while a real ad is loading or showing. A real ad that becomes ready always wins next time.
- Debug/TEST AD mock (MockAdsView): add a switch to force house ads, for QA.

## 3. Analytics (Firebase, existing AnalyticsController)

- `house_ad_show` with params `ad_id`, `placement` (rewarded/interstitial), `game` (the target package short name).
- `house_ad_click` with `ad_id`, `placement`.
- `house_ad_close` with `ad_id`, `placement`, `seconds`.
- `house_ad_catalog` with `result` (ok/cached/failed) and `ads` (eligible count). Send it once per session.
- Add the reason `house_ad` to `ad_result` when a house ad replaced a real ad.
- In the target game, installs from house ads show up in GA via the Play install referrer (utm_medium=house_ad).

## 4. Policy (kids / Families)

- House ads are ads: close after ≤5 s, child-appropriate content, clearly marked "AD", no inadvertent clicks.
- No personal data, no AD_ID. Only an HTTPS GET of public files from GitHub Pages and a local PackageManager check. The Data safety form should need no change; mention it to Dino if you think otherwise.
- `<queries>` for our own package names is allowed and is not QUERY_ALL_PACKAGES.

## 5. Tests

- EditMode:
  - selection rule: the same cases as `tools/validate.py`, including audience, only/exclude, dates, weight 0, self-exclusion, inactive ad, `house_ads:false`;
  - JSON parsing with unknown fields, which must be ignored for forward compatibility;
  - a broken JSON keeps the last cached catalog;
  - the failed-attempt counter and the reward granted after a house ad;
  - the interstitial interval and session limits.
- PlayMode: HouseAdView shows, the close countdown works, the CTA calls the store opener (mocked), and the game is paused and resumed.
- On a phone, offline: no house ads (or cached ones), no hangs.

## 6. Rollout

1. Pilot: Last Charge. After the author approves it, the code moves into the shared package `module-ads` 2.0 (D:\Dino\modules\module-ads); do not copy it 1:1 into other games.
2. Then Tomb's Secrets and Block Bot connect the package, then Hexaliens and Hexoris (audience `teen`, portrait layout), and Stone Age Racing if wanted.
3. Each game: version bump, EditMode/PlayMode tests, Unity only detached and through `D:\Dino\tools\unity_lock.ps1`, and the build path sent to Dino. Dino uploads to Play.
