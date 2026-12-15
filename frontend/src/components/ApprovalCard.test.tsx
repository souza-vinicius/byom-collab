import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApprovalCard } from "./ApprovalCard";
import type { PendingApproval } from "../api/types";

const BASE_APPROVAL: PendingApproval = {
  id: "apr_123",
  batch_id: "batch_1",
  index: 0,
  conversation_id: "conv_1",
  tool: "write_file",
  arguments: { path: "demo.txt", content: "ola" },
  risk_level: "confirm_write",
  diff_preview: "--- a/demo.txt\n+++ b/demo.txt\n@@ -0,0 +1 @@\n+ola",
  description: "Escrever demo.txt",
};

describe("ApprovalCard", () => {
  it("renderiza diff e envia approve, reject com motivo e edit JSON", async () => {
    const onResolve = vi.fn(async () => undefined);
    render(<ApprovalCard approval={BASE_APPROVAL} onResolve={onResolve} />);

    expect(screen.getByText(/\+ola/)).toBeInTheDocument();
    expect(screen.getByText(/write_file/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Aprovar" }));
    await waitFor(() => {
      expect(onResolve).toHaveBeenCalledWith("apr_123", { decision: "approve" });
    });

    const reasonInput = screen.getByPlaceholderText("Motivo opcional da recusa...");
    fireEvent.change(reasonInput, { target: { value: "Arquivo errado" } });
    fireEvent.click(screen.getByRole("button", { name: "Recusar" }));
    await waitFor(() => {
      expect(onResolve).toHaveBeenCalledWith("apr_123", {
        decision: "reject",
        reason: "Arquivo errado",
      });
    });

    fireEvent.click(screen.getByRole("button", { name: "Editar argumentos" }));
    const textareas = screen.getAllByRole("textbox");
    const jsonBox = textareas.find((el) => el.tagName === "TEXTAREA") as HTMLTextAreaElement;

    fireEvent.change(jsonBox, { target: { value: "{invalido" } });
    fireEvent.click(screen.getByRole("button", { name: "Aplicar edição e executar" }));
    expect(screen.getByText(/Expected property name|JSON inválido/i)).toBeInTheDocument();

    fireEvent.change(jsonBox, {
      target: { value: JSON.stringify({ path: "demo.txt", content: "editado" }) },
    });
    fireEvent.click(screen.getByRole("button", { name: "Aplicar edição e executar" }));
    await waitFor(() => {
      expect(onResolve).toHaveBeenCalledWith("apr_123", {
        decision: "edit",
        edited_args: { path: "demo.txt", content: "editado" },
      });
    });
  });
});
