import React, { useEffect, useState } from "react";
import Queue from "./pages/Queue.jsx";
import Conversation from "./pages/Conversation.jsx";
import Chat from "./pages/Chat.jsx";
import { IS_MOCK } from "./api.js";

function parseHash() {
  const raw = (window.location.hash || "#/").replace(/^#/, "");
  const parts = raw.split("/").filter(Boolean);
  // #/ | #/conversations/:id | #/chat/:id
  if (parts[0] === "conversations" && parts[1]) {
    return { page: "conversation", id: decodeURIComponent(parts[1]) };
  }
  if (parts[0] === "chat" && parts[1]) {
    return { page: "chat", id: decodeURIComponent(parts[1]) };
  }
  return { page: "queue" };
}

export default function App() {
  const [route, setRoute] = useState(parseHash());

  useEffect(() => {
    const onHash = () => setRoute(parseHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  if (route.page === "chat") {
    return <Chat id={route.id} />;
  }

  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="#/">
          Dellivery <span>NDR Rescue</span>
        </a>
        <div className="topbar-right">
          {IS_MOCK ? <span className="badge badge-grey">mock data</span> : null}
          <a className="btn btn-ghost" href="#/">
            Queue
          </a>
        </div>
      </header>
      <main className="main">
        {route.page === "conversation" ? (
          <Conversation id={route.id} />
        ) : (
          <Queue />
        )}
      </main>
    </div>
  );
}
