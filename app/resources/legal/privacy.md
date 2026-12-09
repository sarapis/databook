# Privacy note

*Last updated: 2 December 2026.*

Databook.nyc is run by **WeGov.NYC**, a project of **Sarapis**, a 501(c)(3)
nonprofit. Databook is not affiliated with the City of New York. This note says
what we collect, why, who else handles it, and what you can ask us to do. Questions:
**{{contact_email}}**.

## If you just read the site

You do not need an account to use Databook.

- **Google Analytics.** Public pages load Google Analytics, which uses cookies to
  count visits and see which pages are used. Google processes this data under its
  own terms. You can block it with your browser or an extension, and the site still
  works. It does not load on the account pages (your account, reviewing and
  admin pages).
- **Cloudflare** sits in front of the site to deliver pages and stop abuse. It
  sees your IP address and the pages you request.
- **Server logs.** Our servers (at Hetzner, in Ashburn, Virginia, in the United
  States) record each request: IP address, the page,
  the time, and your browser's user-agent string. We keep them for about two
  weeks, to fix problems and keep the site running.
- **Error reports.** When something breaks on our side, technical details of the
  failed request go to Sentry, our error-tracking service.
- **Newsletter.** If you subscribe in the footer, we keep your email address to
  send the newsletter and store it with Airtable. You can unsubscribe at any time. To stop
  abuse, the sign-up is checked by Cloudflare Turnstile.
- **Following.** If you follow something (a civil service title, or your place on one of
  its eligible lists), we keep your email address, what you follow, the changes you chose
  and how often to email you. To track your place on a list we also keep the list number
  you give us; we never ask for your name, and that number is kept only with your follow:
  it is never shown on the site, never in a feed, and never shared. If you follow without
  signing in, we send a link to confirm the address first; an address that is never
  confirmed is deleted after 7 days. When you confirm, we keep your address as a Databook
  account, so you can sign in any time with it to see and change what you follow; it has no
  password and no role, and the first time you sign in you are asked to accept the user terms.
  The account stays if you stop following things; you can ask us to delete it (below). If you
  are signed in, we use your account's address.
  Every email has a link to stop: one click deletes the address and list number kept with that
  follow and keeps only what was followed and the dates (backups may hold them for up to 30
  days); your account keeps your address until you ask us to delete it.
  The emails are sent by Resend. To stop abuse, the form is checked by Cloudflare
  Turnstile, and we keep a scrambled form (a keyed hash) of your IP address and email
  address to limit how many sign-ups one network or address can make; we never store the
  IP address itself. A public feed lists only the City's own facts, never who follows it; a contract's
  feed starts when someone first follows that contract, so it shows that it is followed.
- **The job finder.** If you describe the work you are looking for and choose "Suggest
  titles", what you typed and the optional details you gave (lowest pay, education, whether you
  would take an exam) go to an AI model to pick titles: **DeepSeek V4 Flash, reached through
  OpenRouter**, as for Ask Databook (below), with nothing that names you. We keep the run (what
  you typed, those details, the titles suggested and why) privately with Databook so we can
  check and improve the suggestions; it is never published. Without an account a run is kept
  **30 days**, longer only if you rated it, and is tied to your browser by a scrambled form (a
  keyed hash) of a random id in a cookie, changed each day, never to you. To stop abuse it is
  checked by Cloudflare Turnstile, and we keep a keyed hash of your IP address to limit how many
  runs one network makes. "Search by these words" uses no AI model and keeps nothing.

- **Your places.** If you save addresses under Places (one of them your Home), we keep each with
  your account, with its name, the building, lot and districts it is in and the building's point on
  the map, to link you to them. Your browser looks the address up with the City's own address search
  (NYC Planning's GeoSearch) as you type. Only you see them; they are not shared, and removing a
  place, or deleting your account, deletes it.
- **Following a building or what happens near a place.** A building follow keeps the building's lot
  number (BBL) with your follow; its address is public and is shown in your Feed and emails. A follow
  of what happens near one of your places keeps that place's point and the distance you chose with
  your follow, privately: never on a page, in a feed or in a log, and deleted when you stop the
  follow, remove the place or change its address. As with every follow, who follows what is never
  shown or counted publicly.
- **Your work.** If you tell us where you work (on the Work tab), we keep the civil service
  title and the agency with your account, and, unless you choose not to, the yearly pay rate of
  the Civil List row you picked or the rate you typed. Title, agency and exact pay together can
  point to one person, so we treat them as personal data: only you see them, they are never
  shared, never sent to our data service (only the title and agency codes, which are public,
  are used to look up the page), and removing them, or deleting your account, deletes them. When
  you search the Civil List for your row, the name you type is used for that search only and is
  not kept or logged.
- **Your records.** On the Work tab you can pick your own rows in the City's published Civil
  List, payroll, eligible lists and the City Record's personnel notices. These are already public,
  with names, in NYC Open Data. We
  keep which rows you picked (each row's published columns, which include the name as the City
  publishes it) with your account, only to show them to you. Only you see them; they are never
  shared, never in a log, and unlinking one, or deleting your account, deletes it.
- **About you.** If you choose topics and languages you know on your About Me page, we keep them
  with your account. Only you see them; they are not shared. We use them to send you questions you
  could help answer only if you turn that on there, and it is off until you do. Changing them, or
  deleting your account, deletes what you chose.
- **Volunteering.** If you tell us whether you would like to volunteer, we keep that answer with
  your account so we ask only once.

- **Ask about a project site.** If you ask a project site's assistant a question, the
  question and that site's published pages are sent to an AI model, **DeepSeek V4 Flash,
  reached through OpenRouter**, which passes them to a provider whose policy is not to store
  or train on what it is sent. It answers from the site's pages only. We keep your question
  and its answer privately, not linked to you unless you are signed in, to keep the service
  working. To limit how many questions one device or network can ask, we keep a random id in
  a cookie on your device, and a scrambled form (a keyed hash) of that id and of your IP
  address, made new each day; we never store the IP address itself. The question box is
  checked by Cloudflare Turnstile.

## If you have an account

To contribute, you create an account at **accounts.databook.nyc**, our own sign-in
service, which runs on our servers, not a third party's.

**What we collect**

- Your **name** and **email address**.
- If you signed up before 15 November 2026, the optional answers you gave then: your
  **affiliation**, **what you know about**, and **why you wanted to volunteer**. Admins read
  these to approve accounts. Sign-up no longer asks them.
- If you **apply to volunteer**: your **first and last name**, **why you want to
  volunteer**, and **which version of the contributor release you accepted, and when**.
  Only admins see these.
- Your **sign-in methods**. If you add a **passkey**, we store its public key, not
  your fingerprint, face or PIN, which never leave your device. If you sign in with
  Google, GitHub or LinkedIn, that service tells us your name and email address.
- **What you contribute**: corrections, notes, sources, ratings, and reviewers'
  decisions on them, with who made each and when.
- **Session cookies** that keep you signed in. These are strictly necessary and are
  not used for advertising.
- If you use **Ask Databook**: your **questions**, the **answers** you were given,
  kept as **conversations** until you delete them (so you can come back to one and
  ask a follow-up), which Databook and catalogue lookups each answer used, and how
  many questions you asked each day. Questions are answered by an AI model: by default
  **DeepSeek V4 Flash, reached through OpenRouter**, which passes the question to a
  provider that serves that model; some people may choose **Google's Gemini** model
  instead. The service answering a question (OpenRouter and its provider, or Google)
  receives the question and the conversation it belongs to, and not your name or email
  address. We ask OpenRouter to use only providers whose policy is not to store or train
  on what they are sent. Google's Gemini also reads every question (with the earlier
  questions in its conversation) to sort it by topic, whichever model answers it.
- If you use the **job finder** while signed in: each run (what you typed, your optional
  details, the titles suggested and why) is kept privately with your account, like an Ask
  Databook conversation, and deleting your Ask Databook history or your account deletes it.
  Runs do not count against Ask Databook's daily questions.

**Why:** to let you sign in, to decide who may contribute and review, to show
where each published change came from, and to keep the site safe from abuse.

**Who can see what**

- Your contributions are reviewed before anything is published.
- Published contributions show **your name**, as it appears on your account, unless
  you turn that off on your About Me page; then they are credited to **"a Databook User"**.
  Accounts made before 16 November 2026 keep the choice they had: anonymous unless you
  turned your name on.
- Admins can see your account details and sign-up answers.
- Your Ask Databook questions and answers are **private to you** until you choose
  to publish one. A published answer can be read by anyone with its link; it does
  not name you. Admins can see Ask Databook records to keep the service working.
- You can **delete a conversation** on the chat page, or **your whole Ask Databook
  history** on your account page, at any time. Its private answers are deleted; any
  you published stay published, no longer linked to it.
- We do not sell your data, and we do not use it for advertising.

**Databook Updates.** If you have an account, you get Databook Updates, our occasional email
about Databook, from your first sign-in, or, if your account was made when you confirmed a follow,
from then (we note that you came to it as a follower). You can stop it on your Notifications page or with the
link in any of them, and signing in again does not start it again. To send it, your email address
is kept as a contact in our Resend account, in a Databook Updates list. Stopping takes you off that
list, and so does closing your account.

**Services that handle account data for us:** Resend (sends sign-in and account
emails, and keeps account holders' addresses for Databook Updates), Cloudflare, Hetzner (hosting), Sentry (error reports), OpenRouter and the
model provider it routes to (answer Ask Databook questions with DeepSeek V4 Flash) and
Google (answers Ask Databook questions with its Gemini model for people who choose it,
and sorts every question by topic). If you use
Google, GitHub or LinkedIn to sign in, that service handles the sign-in under its
own privacy policy.

**How long we keep it:** for as long as you have an account. If you ask us to
delete your account, we delete your name, email address, sign-up answers and volunteer application, and
your Ask Databook conversations and private answers.
Contributions that were already published stay published under their open licence,
credited to "a Databook User". Backups may hold deleted data for up
to 30 days before they expire.

**Your choices.** You can see and correct your details, change whether you are
credited by name, remove a sign-in method, or ask us to delete your account. Write
to **{{contact_email}}**.

**Age.** Accounts are for people aged 18 or older.

## Changes

If we change this note in a way that matters, we will say so on this page and,
for account holders, by email.
