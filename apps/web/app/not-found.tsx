import { Button, EmptyState } from "@mos/ui";
import Link from "next/link";

export default function NotFound() {
  return (
    <main className="mx-auto mt-24 max-w-md px-4">
      <EmptyState title="Not found">
        <p>This page does not exist, or you do not have access to it.</p>
        <Button asChild variant="secondary" className="mt-4">
          <Link href="/o">Back to your organizations</Link>
        </Button>
      </EmptyState>
    </main>
  );
}
