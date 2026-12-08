This is a [Next.js](https://nextjs.org) project bootstrapped with [`create-next-app`](https://nextjs.org/docs/app/api-reference/cli/create-next-app).

## Getting Started

First, run the development server:

```bash
npm run dev
# or
yarn dev
# or
pnpm dev
# or
bun dev
```

Open [http://localhost:3000](http://localhost:3000) with your browser to see the result.

You can start editing the page by modifying `app/page.tsx`. The page auto-updates as you edit the file.

This project uses [`next/font`](https://nextjs.org/docs/app/building-your-application/optimizing/fonts) to automatically optimize and load [Geist](https://vercel.com/font), a new font family for Vercel.

## Learn More

To learn more about Next.js, take a look at the following resources:

- [Next.js Documentation](https://nextjs.org/docs) - learn about Next.js features and API.
- [Learn Next.js](https://nextjs.org/learn) - an interactive Next.js tutorial.

You can check out [the Next.js GitHub repository](https://github.com/vercel/next.js) - your feedback and contributions are welcome!

## Deploy on Vercel

The easiest way to deploy your Next.js app is to use the [Vercel Platform](https://vercel.com/new?utm_medium=default-template&filter=next.js&utm_source=create-next-app&utm_campaign=create-next-app-readme) from the creators of Next.js.

Check out our [Next.js deployment documentation](https://nextjs.org/docs/app/building-your-application/deploying) for more details.

## Test the preparation flow

Start the API with the root `.env` (including SeaweedFS and Ollama settings) and start this UI as described above. Sign in, select a project, upload a Python script, and choose **Prepare pipeline**. Check that progress follows the graph and that the result and history are available after completion and page refresh.

Test the three supported options:

1. Leave both options off to prepare a refactored script and build manifest.
2. Enable **Build and push image** to also publish the image and compile the pipeline. The API process needs Docker access and the configured image repository.
3. Enable both options to also upload the pipeline definition. The API process needs the configured Kubeflow host, namespace, and token. Confirm the pipeline name and ID appear in the result.

Uploading a pipeline definition does not start a Kubeflow run. Job history is held by the API process and disappears on restart. Full image builds can take a long time. The existing cluster object-storage issue may affect a separately started pipeline run even if preparation and upload succeed.

The UI suite includes a UI-to-API test that starts a temporary local FastAPI server and uses the real UI HTTP client and API routes. It substitutes authentication, in-memory storage, and the graph; it does not require external services or test real authentication. Run it with `npm test -- --run app/chat/page.api-integration.test.tsx` from this directory. The test needs permission to bind a localhost port and a uv-managed API environment.
