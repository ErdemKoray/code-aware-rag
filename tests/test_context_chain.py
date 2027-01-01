"""The chain of a question, from the screen to the data, in a small shop (S30)."""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

import pytest
from context_fixture import DIM, MODEL, SIZES, World
from qdrant_client import QdrantClient

from coderag.context import chain
from coderag.context.build import ContextParams, build_context
from coderag.context.chain import ChainGraph, Layer, Question, follow, has_chain
from coderag.context.expand import ExpandParams, expand
from coderag.embed.fake import FakeEmbedder
from coderag.embed.text import embedding_text
from coderag.graph.build import build_graph, read_repository
from coderag.graph.schema import open_graph
from coderag.index.fusion import FusionParams
from coderag.index.store import ChunkStore

MANY = "\n".join(f"def report_{n}():\n    return money({n})\n\n" for n in range(chain.MANY))
SHOP = {
    "server/main.py": """from fastapi import FastAPI

from server import carts, shoes

app = FastAPI()


@app.get("/api/shoes")
def list_shoes():
    return money(shoes.find_shoes())


@app.delete("/api/shoes/{shoe_id}")
def delete_shoe(shoe_id: int):
    shoes.check_owner(shoe_id)
    return shoes.remove_shoe(shoe_id)


@app.post("/api/carts")
def fill_cart():
    return carts.fill()


def nightly_job():
    return shoes.remove_shoe(0)


def money(amount):
    return f"{amount} EUR"


"""
    + MANY,
    "server/shoes.py": """from server.db import run


def find_shoes():
    return run("SELECT id, name FROM shoes WHERE gone IS NULL")


def check_owner(shoe_id):
    if shoe_id < 0:
        raise ValueError("not yours")


def remove_shoe(shoe_id):
    return run("DELETE FROM shoes WHERE id = :id")
""",
    "server/carts.py": "def fill():\n    return []\n",
    "server/db.py": "def run(text):\n    return text\n",
    "web/package.json": '{"name": "web", "dependencies": {"react": "19"}}',
    "web/src/api.ts": """export async function getShoes() {
  return fetch("/api/shoes");
}

export async function deleteShoe(id: string) {
  return fetch(`/api/shoes/${id}`, { method: "DELETE" });
}

export async function fillCart() {
  return fetch("/api/carts", { method: "POST" });
}
""",
    "web/src/useShoes.ts": """import { deleteShoe, getShoes } from "./api";

export function useShoes() {
  const load = () => getShoes();
  const remove = (id: string) => deleteShoe(id);
  return { load, remove };
}
""",
    "web/src/ShoeList.tsx": """import { Trash } from "./Trash";
import { useShoes } from "./useShoes";

export function ShoeList() {
  const { load, remove } = useShoes();
  load();
  return <Trash onDelete={remove} label={short("Delete")} />;
}

export function short(text: string) {
  return text.slice(0, 3);
}
""",
    "web/src/Trash.tsx": """export function Trash({ onDelete, label }) {
  return <button onClick={() => onDelete("1")}>{label}</button>;
}
""",
    "web/src/Cart.tsx": """import { fillCart } from "./api";

export function Cart() {
  fillCart();
  return <p>Cart</p>;
}
""",
    "web/src/Cart.test.tsx": """import { fillCart } from "./api";

export function Probe() {
  fillCart();
  return <p>Probe</p>;
}
""",
}
WORDS = FusionParams(k=10, dense_weight=0.0)  # by words alone: what a test can foresee


@dataclass
class Shop(World):
    embedder: FakeEmbedder

    def names(self, text: str | None, *results: str) -> list[str]:
        """What the walk finds for a question and its search results, by name, the best first."""
        links = follow(self.graph, self.store, [self.hit(r) for r in results], self.asks(text))
        by_id = {chunk.id: name for name, chunk in self.chunks.items()}
        return [by_id[link.chunk_id] for link in links]

    def asks(self, text: str | None) -> Question | None:
        return Question(text, self.embedder.embed_query(text), WORDS) if text else None


def build(files: dict[str, str], tmp: Path) -> Iterator[Shop]:
    for path, text in files.items():
        file = tmp / "shop" / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8", newline="\n")
    read = read_repository(tmp / "shop", *SIZES, "all")
    build_graph(read, tmp / "graph.sqlite")
    graph = open_graph(tmp / "graph.sqlite")
    client = QdrantClient(path=str(tmp / "qdrant"))
    store = ChunkStore(client, "chunks", DIM, MODEL)
    store.ensure()
    embedder = FakeEmbedder(dim=DIM, model=MODEL)
    chunks = [chunk for file in read for chunk in file.chunks]
    texts = [embedding_text(chunk) for chunk in chunks]
    store.upsert(chunks, texts, embedder.embed_documents(texts))
    by_name: dict[str, object] = {}
    for chunk in chunks:
        by_name.setdefault(chunk.qualname or chunk.path, chunk)
    try:
        yield Shop(tmp / "shop", graph, store, by_name, embedder)
    finally:
        graph.close()
        client.close()


@pytest.fixture
def shop(tmp_path) -> Iterator[Shop]:
    yield from build(SHOP, tmp_path)


def test_from_a_screen_down_to_the_data_and_the_question_chooses_at_the_fork(shop):
    found = shop.names("How is a shoe removed when I delete it?", "ShoeList")
    removing = ["deleteShoe", "delete_shoe", "remove_shoe"]

    assert set(removing) < set(found)
    # Four steps end at the endpoints for the other branch; what was asked for stands before it.
    assert found.index("deleteShoe") < found.index("getShoes")
    assert found.index("delete_shoe") < found.index("list_shoes")
    assert "Cart" not in found and "fill_cart" not in found

    listing = shop.names("Which endpoint lists the shoes?", "ShoeList")
    assert listing.index("list_shoes") < listing.index("delete_shoe")


def test_from_a_service_up_to_the_screen_and_down_to_the_other_services(shop):
    found = shop.names("delete a shoe", "remove_shoe")

    assert {"delete_shoe", "deleteShoe", "useShoes"} < set(found)
    assert "check_owner" in found  # another service of the same endpoint
    assert "nightly_job" not in found  # a caller that no endpoint leads to
    # What sends the request was reached upwards: its other requests are of other chains.
    assert "getShoes" not in found and "list_shoes" not in found


def test_a_part_of_a_screen_that_sends_nothing_goes_by_the_one_that_shows_it(shop):
    found = shop.names("delete a shoe", "Trash")

    assert {"ShoeList", "useShoes", "deleteShoe"} < set(found)
    assert "short" not in found  # no link of a chain


def test_helpers_lists_of_endpoints_and_tests_are_no_part_of_it(shop):
    graph = ChainGraph(shop.graph)
    by_name = {node.qualname: node.id for node in graph.nodes.values()}

    assert graph.is_helper(by_name["money"])
    assert graph.layer(by_name["money"]) is None
    assert "money" not in shop.names("list the shoes", "list_shoes")
    assert "Probe" not in by_name
    assert {
        name: graph.layer(by_name[name]) for name in ("Trash", "short", "useShoes")
    } == dict.fromkeys(("Trash", "short", "useShoes"), Layer.SCREEN)
    layers = {"getShoes": "request", "list_shoes": "endpoint", "check_owner": "service"}
    assert {name: graph.layer(by_name[name]) for name in layers} == layers
    assert graph.layer(by_name["find_shoes"]) is Layer.DATA


def test_every_result_starts_the_walk_not_only_the_first(shop):
    found = shop.names("carts and shoes", "ShoeList", "Cart")
    assert {"deleteShoe", "fillCart", "fill_cart"} < set(found)


def test_the_walk_is_short_and_adds_few_chunks(shop, monkeypatch):
    monkeypatch.setattr(chain, "STEPS", 2)
    near = {"ShoeList", "useShoes", "deleteShoe", "getShoes"}
    assert set(shop.names("delete a shoe", "ShoeList")) == near
    monkeypatch.setattr(chain, "STEPS", 4)
    monkeypatch.setattr(chain, "CHUNKS", 2)
    found = shop.names("delete a shoe", "ShoeList")
    assert len(found) == 3 and "ShoeList" in found


def test_the_limit_leaves_every_layer_its_best_piece(shop, monkeypatch):
    results = [shop.hit("ShoeList")]
    question = shop.asks("list the shoes")
    whole = follow(shop.graph, shop.store, results, question)
    best = {layer: next(one for one in whole if one.layer is layer) for layer in Layer}
    monkeypatch.setattr(chain, "CHUNKS", 4)  # the screen is the result itself

    found = follow(shop.graph, shop.store, results, question)

    assert [one for one in whole if one in best.values()] == found
    assert len(found) == len(Layer) < len(whole)


def test_without_a_question_a_fork_is_divided_evenly(shop):
    requests = ("getShoes", "deleteShoe")
    evenly = [name for name in shop.names(None, "useShoes") if name in requests]
    asked = [name for name in shop.names("delete a shoe", "useShoes") if name in requests]
    assert evenly == ["getShoes", "deleteShoe"]  # the same weight, in the order of the file
    assert asked == ["deleteShoe", "getShoes"]
    links = follow(shop.graph, shop.store, [shop.hit("useShoes")], None)
    assert {link.reason for link in links if link.layer is Layer.REQUEST} == {
        "request of web/src/useShoes.ts::useShoes (result 1)"
    }


def test_the_same_question_gives_the_same_chain(shop):
    first = shop.names("delete a shoe", "ShoeList", "Cart")
    assert first == shop.names("delete a shoe", "ShoeList", "Cart")


def test_where_no_adapter_reads_the_endpoints_the_way_to_the_data_is_the_chain(tmp_path):
    main = "\n".join(one for one in SHOP["server/main.py"].split("\n") if one[:1] != "@")
    for made in build({**SHOP, "server/main.py": main}, tmp_path):
        assert not ChainGraph(made.graph).endpoints
        found = made.names("delete a shoe", "remove_shoe")
        assert {"delete_shoe", "nightly_job"} < set(found)
        assert "delete_shoe" not in made.names("whose shoe", "check_owner")  # leads to no data


def test_the_order_of_a_context_with_the_chain(shop):
    question = shop.asks("How is a shoe removed when I delete it?")
    order = ["ShoeList", "money", "report_1", "report_2", "report_3", "report_4", "delete_shoe"]
    results = [shop.hit(name) for name in (*order, "fill", "report_5")]
    params = ExpandParams(seeds=8, fill_to=9, links="chain")

    pieces = expand(results, shop.graph, shop.store, params, question)
    names = [piece.hit.qualified_name for piece in pieces]

    assert names[:5] == order[:5]
    # The best piece of every layer, where it is not there yet, then the rest by turns.
    assert names[5] == "deleteShoe" and pieces[6].hit.qualified_name == "delete_shoe"
    assert pieces[6].reason == "search result 7"
    assert pieces[5].reason == "request of web/src/ShoeList.tsx::ShoeList (result 1)"
    assert names[-1] == "report_5"  # what fills the room that is left
    assert [piece.priority for piece in pieces] == list(range(len(pieces)))
    assert len({piece.hit.chunk_id for piece in pieces}) == len(pieces)


def test_the_chain_needs_a_question_and_calls_of_a_front_end(shop, tmp_path):
    results = [shop.hit("ShoeList"), shop.hit("delete_shoe")]
    chosen = ContextParams(ExpandParams(links="chain"), 4_000)
    names = ContextParams(ExpandParams(links="names"), 4_000)
    asked = shop.asks("delete a shoe")

    def pack(params: ContextParams, question: Question | None, made: Shop = shop):
        return build_context(results, made.graph, made.store, params, question)

    assert pack(chosen, asked) != pack(names, asked)
    assert pack(chosen, None) == pack(names, asked) == pack(names, None)
    evenly = replace(chosen, expand=replace(chosen.expand, asks_at_forks=False))
    assert "request of" in pack(evenly, asked).render()

    only_server = {path: text for path, text in SHOP.items() if path.startswith("server")}
    for made in build(only_server, tmp_path / "other"):
        assert has_chain(shop.graph) and not has_chain(made.graph)
        results = [made.hit("delete_shoe")]
        assert pack(chosen, asked, made) == pack(names, asked, made)
