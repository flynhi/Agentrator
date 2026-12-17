// Adapted from omnigent (https://github.com/omnigent-ai/omnigent, web/src/components/ui/spinner.tsx),
// Copyright (2026) Databricks, Inc., Apache License 2.0. Modified for Agentrator: unchanged apart from this header.
import { cn } from "@/lib/utils";
import { Loader2Icon } from "lucide-react";

function Spinner({ className, ...props }: React.ComponentProps<"svg">) {
  return (
    <Loader2Icon
      role="status"
      aria-label="Loading"
      className={cn("size-4 animate-spin", className)}
      {...props}
    />
  );
}

export { Spinner };
