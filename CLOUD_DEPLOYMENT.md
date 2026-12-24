# Beginner deployment guide: Supabase + Google Cloud Run

This guide walks through deploying Inkrealm for a small, invite-only soft launch.
You do not need to install Docker. Google Cloud builds the app from this folder.

## Before you start

What is already prepared in this project:

- FastAPI app startup for Cloud Run: [`Procfile`](./Procfile)
- Python dependencies for the cloud build: [`requirements.txt`](./requirements.txt)
- Supabase tables and access rules: [`supabase/schema.sql`](./supabase/schema.sql)
- Secret and local-data ignore rules: [`.gitignore`](./.gitignore)

What is not done yet:

- No Supabase or Google Cloud project has been created or deployed for you.
- Local accounts and content are not automatically copied to Supabase.
- Pinterest OAuth tokens are kept in memory, so Pinterest is not reliable on Cloud Run.
- Reader page progress and passage bookmarks do not exist in the current app.

You will need a Google account, a Supabase account, and a billing-enabled Google
Cloud project. Free allowances have limits; they are not a promise of unlimited,
zero-cost hosting. Set a billing budget alert before deploying.

## Part 1: Check the app locally

Open PowerShell in the Inkrealm project folder. Run the tests:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

To preview the local app, run:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/login`. This local preview uses local storage unless
you deliberately configure Supabase environment variables. Do not confuse a
successful local preview with a deployed cloud app.

## Part 2: Create and prepare Supabase

1. Sign in to [Supabase](https://supabase.com/) and create a project.
2. Choose a region reasonably close to the Google Cloud Run region you plan to use.
   Save the database password in a password manager; Inkrealm does not need that
   password for its normal operation.
3. In the Supabase project, open **SQL Editor**, create a query, paste the contents
   of [`supabase/schema.sql`](./supabase/schema.sql), and run it. This creates the
   profile, private workspace, shared updates, and comments tables.
4. Open **Authentication > Providers > Email**. Enable email signup and email
   confirmation.
5. Set up a custom SMTP sender under **Authentication > Emails > SMTP Settings**
   before inviting testers. Supabase's default sender is for testing: it only
   sends to authorized team addresses and currently has a very low rate limit
   (2 emails per hour; limits can change). Choose an SMTP service, verify your
   sending domain, and follow that provider's setup instructions. A free SMTP
   plan, if offered, will also have limits.
6. Open **Project Settings > API** (the exact menu label may change). Copy:
   - Project URL
   - `anon` / publishable key
   - `service_role` key

   Treat the `service_role` key like a password. Never put it in a web page,
   JavaScript, a public repository, or a message. It bypasses database row-level
   security.

The app stores each user's current workspace JSON in a private PostgreSQL row.
Community updates and comments are stored in separate shared tables. Supabase
Auth, not Inkrealm's SQLite database, stores hosted account credentials.

## Part 3: Create a Google Cloud project

1. Open the [Google Cloud Console](https://console.cloud.google.com/).
2. Create a new project, or select a project you are allowed to use.
3. Attach a billing account. Google Cloud requires billing to be enabled even if
   your usage stays within free allowances.
4. In **Billing**, create a budget and email alert. A budget is an alert, not a
   hard spending cap.
5. Pick a Cloud Run region close to your users and, if practical, close to the
   Supabase project.
6. Install the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) for
   Windows. Open a new PowerShell window and sign in:

   ```powershell
   gcloud init
   ```

   Follow the browser prompts and select the Google Cloud project you created.
   Confirm the selected project:

   ```powershell
   gcloud config get-value project
   ```

7. Enable the APIs used to build and run the app:

   ```powershell
   gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
   ```

## Part 4: Store the Supabase secret safely

Do not paste the service-role key into the deploy command. Store it in Secret
Manager instead:

1. In Google Cloud Console, open **Security > Secret Manager** and click
   **Create Secret**.
2. Name it `inkrealm-supabase-service-role`.
3. Paste the Supabase `service_role` key as the secret value and create the secret.
4. Give the Cloud Run service identity permission to read this secret:
   - Find the identity Cloud Run will use. For a default setup, it is usually
     `PROJECT_NUMBER-compute@developer.gserviceaccount.com`. If you select a
     different service account for Cloud Run, use that account instead.
   - On the secret's **Permissions** page, grant that identity the
     **Secret Manager Secret Accessor** role.

If a deployment reports that it cannot access the secret, this permission is
the first thing to check. Google documents the steps in
[Make a secret accessible to Cloud Run](https://cloud.google.com/run/docs/configuring/services/secrets).

## Part 5: Deploy Inkrealm

In PowerShell, change to the project root (the folder containing `Procfile` and
`requirements.txt`). Replace the example values below with your project URL,
anon key, and selected region. The anon key is not a password, but keep all
configuration values out of committed source files.

```powershell
gcloud run deploy inkrealm `
  --source . `
  --region YOUR_REGION `
  --allow-unauthenticated `
  --set-env-vars "INKREALM_STORAGE_BACKEND=supabase,SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co,SUPABASE_ANON_KEY=YOUR_SUPABASE_ANON_KEY" `
  --set-secrets "SUPABASE_SERVICE_ROLE_KEY=inkrealm-supabase-service-role:1"
```

Replace `YOUR_REGION`, `YOUR_PROJECT_REF`, and `YOUR_SUPABASE_ANON_KEY`. Keep the
secret key out of this command; Cloud Run reads it from Secret Manager. If Google
asks to enable an API or create an Artifact Registry repository, approve it.
When deployment succeeds, the command prints an HTTPS service URL. Open
`https://YOUR_CLOUD_RUN_HOST/login` to reach the app.

`--allow-unauthenticated` makes the website reachable to the public; Inkrealm's
pages still require users to sign in. Do not put private writing or real user
data in the first deployment.

## Part 6: Set the email confirmation URL

After Cloud Run prints the service URL:

1. In Supabase, open **Authentication > URL Configuration**.
2. Set **Site URL** to the Cloud Run URL, for example
   `https://inkrealm-abc123-uc.a.run.app`.
3. Add this exact URL to the allowed redirect URLs:
   `https://YOUR_CLOUD_RUN_HOST/login?verified=1`
4. Tell Cloud Run which public URL to use for confirmation emails:

   ```powershell
   gcloud run services update inkrealm `
     --region YOUR_REGION `
     --update-env-vars "INKREALM_PUBLIC_URL=https://YOUR_CLOUD_RUN_HOST"
   ```

This creates a new Cloud Run revision. Wait until it is ready before testing
signup. If you later add a custom domain, update `INKREALM_PUBLIC_URL`, the
Supabase Site URL, and the allowed redirect URL to use that domain.

## Part 7: Test the hosted app

Use test accounts and non-sensitive sample writing first.

1. Open `https://YOUR_CLOUD_RUN_HOST/login`.
2. Create an account with an email address you can access. Confirm the email
   using the link that arrives in your inbox, then sign in.
3. Switch the same account between Author, Reader, and Cover Artist.
4. Save a private item (for example, a sticky note or draft), reload the page,
   sign out and back in, and check that it remains.
5. Create a second test account. Confirm its private workspace does not show the
   first account's private item.
6. Create a community update and test replies with the supported roles.
7. Open **Cloud Run > inkrealm > Logs** in Google Cloud Console if a page fails.
   A missing table usually means `supabase/schema.sql` was not run; a missing
   secret usually means the Cloud Run identity lacks Secret Accessor permission.

To confirm records exist without exposing them publicly, use Supabase's SQL
Editor while signed into the project. Do not run queries that display passwords
or access tokens; Inkrealm does not store hosted account passwords in its tables.

## Before inviting real users

Treat the first deployment as a private test, not a market-ready service. Before
a public soft launch:

- **Email delivery:** configure and test custom SMTP. The default Supabase sender
  cannot reliably send to the public and has a strict rate limit.
- **Account recovery and abuse controls:** the app does not yet provide a
  password-reset flow or app-level signup/login rate limiting. Add and test
  these before open registration; review Supabase Auth rate limits as well.
- **Privacy and support:** replace the draft contact section on `/privacy` with
  a real operator contact and publish a clear policy explaining what account
  and writing data is stored and how users can request deletion.
- **Existing content:** local SQLite/JSON data is not imported. Existing users
  must create and verify hosted accounts; their old passwords cannot be copied
  into Supabase Auth. Back up local data before planning a separate content import.
- **Backups and availability:** the Supabase Free plan can pause projects after
  a week of inactivity and does not provide downloadable database backups.
  Decide whether that risk is acceptable before inviting users who rely on
  persistent writing. Review current limits and pricing before launch.
- **Pinterest:** keep the feature unconfigured for now. Its OAuth tokens are
  process-memory-only and can disappear when Cloud Run starts another instance.
  Durable encrypted token storage and an approved Pinterest app are needed first.
- **Reader progress:** page/percentage progress and passage bookmarks are not
  implemented yet, so there is nothing for the cloud database to preserve for
  those features.
- **Costs:** Cloud Run and Supabase both have quotas and can charge for usage
  above included allowances. Check the live [Cloud Run pricing](https://cloud.google.com/run/pricing)
  and [Supabase pricing](https://supabase.com/pricing); budget alerts do not
  automatically stop spending.

For a small test, the Supabase Free plan lists 50,000 monthly active users and
500 MB of database storage, but also pauses inactive projects and lacks
downloadable database backups. Those limits are not a production guarantee.

## Official setup references

- [Install the Google Cloud CLI](https://cloud.google.com/sdk/docs/install)
- [Deploy source code to Cloud Run](https://cloud.google.com/run/docs/deploying-source-code)
- [Cloud Run Python buildpacks and entrypoints](https://docs.cloud.google.com/docs/buildpacks/python)
- [Cloud Run Secret Manager configuration](https://cloud.google.com/run/docs/configuring/services/secrets)
- [Supabase email and custom SMTP](https://supabase.com/docs/guides/auth/auth-smtp)
- [Supabase Auth redirect URLs](https://supabase.com/docs/guides/auth/redirect-urls)
- [Supabase production checklist](https://supabase.com/docs/guides/deployment/going-into-prod)
