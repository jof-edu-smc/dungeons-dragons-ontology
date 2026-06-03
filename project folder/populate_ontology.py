from __future__ import annotations

import sys
import json
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Iterable, Optional
from pprint import PrettyPrinter
import urllib.parse
from urllib.error import URLError, HTTPError
from rdflib import Graph, Literal, Namespace, OWL, RDF, RDFS, URIRef, XSD # type: ignore
from SPARQLWrapper import JSON, SPARQLWrapper # type: ignore

pretty = PrettyPrinter(indent=2)
SCRIPT_DIR = Path(__file__).resolve().parent
BASE_ONTOLOGY_PATH = SCRIPT_DIR / "ferraro-mini-project.owl"
OUTPUT_DIR = SCRIPT_DIR / "ontologies"

LOCAL = Namespace("http://www.jonathanoferraro.com/ontologies/2026/4/dnd-books-ontology#")
WD = Namespace("http://www.wikidata.org/entity/")
DNDWIKI = Namespace("http://dnd-wiki.org/wiki/Special:URIResolver/")
DBPEDIA = Namespace("http://dbpedia.org/resource/")
SWIVT = Namespace("http://semantic-mediawiki.org/swivt/1.0#")
PROP = Namespace("http://dnd-wiki.org/wiki/Special:URIResolver/Property-3A")

WIKIDATA_ENDPOINT_URL = "https://query.wikidata.org/sparql"
DBPEDIA_ENDPOINT_URL = "https://dbpedia.org/sparql"

WIKIDATA_QUERY = """SELECT DISTINCT ?book ?bookLabel ?author ?authorLabel ?character ?characterLabel ?occupation ?occupationLabel ?instanceOf ?instanceOfLabel ?pob ?pobLabel WHERE {
  ?book wdt:P1434 wd:Q853499.
  ?book wdt:P31/wdt:P279* wd:Q7725634.
  ?book wdt:P50 ?author.
  ?book wdt:P674 ?character.
  OPTIONAL { ?character wdt:P19 ?pob . }
  OPTIONAL { ?character wdt:P106 ?occupation . }
  OPTIONAL { ?character wdt:P31 ?instanceOf . }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
LIMIT 500"""

@dataclass
class OntologyBuildContext:
	graph: Graph = field(default_factory=Graph)
	wikidata_results: dict | None = None


def ensure_output_directory() -> None:
    """Create the output directory for added ontology files if needed.

    Returns:
    - None: This function creates directories as a side effect.
    """
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def build_graph() -> Graph:
    """Load the base ontology file and bind the namespaces used by the pipeline.

    Returns:
    - Graph: The initialized RDF graph with bound namespaces and parsed ontology.
    """
    graph = Graph()
    graph.bind("local", LOCAL)
    graph.bind("wd", WD)
    graph.bind("dndwiki", DNDWIKI)
    graph.bind("dbpedia", DBPEDIA)
    graph.bind("swivt", SWIVT)
    graph.bind("prop", PROP)

    try:
        graph.parse(BASE_ONTOLOGY_PATH, format="xml")
    except Exception as exc:
        raise FileNotFoundError(
            f"Could not parse base ontology at {BASE_ONTOLOGY_PATH}."
        ) from exc

    return graph

def wikidata_fallback(exc: Exception) -> dict:
    """Fallback function to load Wikidata results from a local JSON file on error.

    Arguments:
    - exc (Exception): The exception that triggered the fallback.

    Returns:
    - dict: The loaded Wikidata results from the local file.
    """
    print(f"Error fetching Wikidata results: {exc}")
    print("Attempting to load fallback data from 'query.json'...")
    
    try:
        with open("query.json", "r", encoding="utf-8") as f:
            json_file = json.load(f)

    except Exception as file_exc:
        print(f"Failed to load fallback data: {file_exc}")
        raise RuntimeError("Unable to fetch Wikidata results or load fallback data.") from file_exc
    
    # If the fallback file already matches SPARQL JSON, return it directly.
    if isinstance(json_file, dict) and "results" in json_file and isinstance(json_file["results"].get("bindings"), list):
        results = json_file
    else:
        # Normalize other common shapes into SPARQL "bindings"
        bindings = []
        vars_set = set()

        if isinstance(json_file, list):
            rows = json_file
        elif isinstance(json_file, dict):
            rows = [json_file]
        else:
            rows = []

        for row in rows:
            if not isinstance(row, dict):
                continue
            binding = {}
            for k, v in row.items():
                vars_set.add(k)
                # If already in SPARQL binding shape, use as-is
                if isinstance(v, dict) and "value" in v and "type" in v:
                    binding[k] = v
                else:
                    val = "" if v is None else str(v)
                    if val.startswith("http://") or val.startswith("https://"):
                        binding[k] = {"type": "uri", "value": val}
                    else:
                        binding[k] = {"type": "literal", "value": val}
            bindings.append(binding)

        results = {"head": {"vars": list(sorted(vars_set))}, "results": {"bindings": bindings}}
    return results

def get_results(endpoint_url: str, query: str) -> dict:
    """Execute a SPARQL query against an endpoint and return JSON results.

    Arguments:
    - endpoint_url (str): SPARQL endpoint URL to query.
    - query (str): SPARQL query string to execute.

    Returns:
    - dict: JSON-decoded SPARQL response payload.
    """
    user_agent = f"WDQS-example Python/{sys.version_info[0]}.{sys.version_info[1]}"
    sparql = SPARQLWrapper(endpoint_url, agent=user_agent)
    sparql.setQuery(query)
    sparql.setReturnFormat(JSON)
    # if WIKIDATA_ENDPOINT_URL in endpoint_url:
    #     return wikidata_fallback("CUSTOM FALLBACK")
    # else:
    #     return sparql.query().convert()
    
    try:
        print(f"Querying SPARQL endpoint at {endpoint_url}")
        results = sparql.query().convert()
    except HTTPError as exc:
        if getattr(exc, "code", None) == 429:
            print("SPARQL endpoint returned 429 Too Many Requests — using local fallback (query.json).")
        else:
            print(f"SPARQL HTTP error: {exc} — using local fallback (query.json).")
        if WIKIDATA_ENDPOINT_URL in endpoint_url:
            return wikidata_fallback(exc)
        else:
            raise
    except URLError as exc:
        print(f"SPARQL endpoint network error: {exc} — using local fallback (query.json).")
        if WIKIDATA_ENDPOINT_URL in endpoint_url:
            return wikidata_fallback(exc)
        else:
            raise
    except Exception as exc:
        print(f"Unexpected error querying SPARQL endpoint: {exc}")
        raise
    return results

def make_valid_uriref(uri: str) -> Optional[URIRef]:
    """Validate and normalize an external URI string and return a URIRef or None.

    - Ensures the scheme is http/https and that a network location is present.
    - Unquotes the path and reconstructs a normalized URL to avoid brittle string ops.
    """
    try:
        parts = urllib.parse.urlsplit(uri)
    except Exception:
        return None

    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None

    # Unquote the path to make labels human-readable when needed
    path = urllib.parse.unquote(parts.path)
    normalized = urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))
    return URIRef(normalized)


def last_path_segment(uri: str) -> str:
    """Return the last path segment of a URI (unquoted)."""
    parts = urllib.parse.urlsplit(uri)
    return PurePosixPath(urllib.parse.unquote(parts.path)).name


def write_graph_to_file(graph: Graph, filename: Path) -> None:
    """Serialize the current RDF graph to an OWL/XML file on disk.

    Arguments:
    - graph (Graph): RDF graph to serialize.
    - filename (Path): Destination file path for the serialized ontology.

    Returns:
    - None: Writes to disk as a side effect.
    """
    try:
        graph.serialize(destination=str(filename), format="xml")
        print(f"Graph successfully written to {filename}")
    except Exception as exc:
        print(f"Error writing graph to file: {exc}")


def escape_sparql_literal(value: str) -> str:
    """Escape a string so it can be safely embedded in a SPARQL literal.

    Arguments:
    - value (str): Raw string to escape for SPARQL literal usage.

    Returns:
    - str: Escaped literal-safe string.
    """
    return value.replace("\\", "\\\\").replace('"', '\\"')


def local_name_from_label(label: str) -> str:
    """Convert a display label into a local ontology-friendly identifier.

    Arguments:
    - label (str): Human-readable label to normalize.

    Returns:
    - str: Normalized local-name-friendly identifier.
    """
    return (
        label.replace(" ", "_")
        .replace("'", "")
        .replace("-", "_")
        .replace("_(Forgotten_Realms)", "")
        .replace(" (Forgotten Realms)", "")
        .replace("_(Dungeons_&_Dragons)", "")
	)


def wiki_subject_fragment(page_name: str) -> str:
    """Convert a wiki page name into the encoded D&D Wiki subject fragment.

    Arguments:
    - page_name (str): Raw wiki page name.

    Returns:
    - str: Encoded URI fragment for D&D Wiki RDF subjects.
    """
    return page_name.replace(" ", "_").replace("(", "-28").replace(")", "-29")

def fetch_wikidata_results() -> dict:
    """Fetch the Wikidata rows used to seed the ontology A-box.

    Returns:
    - dict: Wikidata query results in SPARQL JSON format.
    """
    return get_results(WIKIDATA_ENDPOINT_URL, WIKIDATA_QUERY)
        

def fetch_races(graph: Graph) -> list:
    """Fetch a list of D&D character races from the local ontology.

    Arguments:
    - graph (Graph): RDF graph containing ontology schema and individuals.

    Returns:
    - list: Lowercased race labels derived from subclasses of Race.
    """
    query = """
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        SELECT ?race ?label WHERE {
        ?race rdfs:subClassOf+ <http://www.jonathanoferraro.com/ontologies/2026/4/dnd-books-ontology#Race> .
        OPTIONAL { ?race rdfs:label ?label . }
        }
    """
    races = graph.query(query)
    return [str(row.label).lower() for row in races]

def fetch_characters(graph: Graph) -> list:
    """Fetch a list of local character individuals and their labels from the graph.

    Arguments:
    - graph (Graph): RDF graph to query for character individuals.

    Returns:
    - list: List of tuples containing character URIRefs and their labels.
    """
    query = """
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        SELECT ?char ?label WHERE {
            ?char a <http://www.jonathanoferraro.com/ontologies/2026/4/dnd-books-ontology#Character> .
            ?char rdfs:label ?label .
        }"""
    characters = graph.query(query)
    return [(row.char, str(row.label)) for row in characters]
    
def populate_from_wikidata(graph: Graph, results: dict) -> None:
    """Populate characters, books, authors, and optional birth places from Wikidata.

    Arguments:
    - graph (Graph): RDF graph to add with Wikidata-derived triples.
    - results (dict): SPARQL JSON results returned from Wikidata.

    Returns:
    - None: Mutates the graph in place.
    """
    
    races = fetch_races(graph)
    print(f"Processing Wikidata results and linking to local ontology")
    for result in results["results"]["bindings"]:
        # print(f"Processing character: {result['characterLabel']['value']}")
        wikidata_uri = result["character"]["value"]
        character_name = result["characterLabel"]["value"]
        character_individual = LOCAL[local_name_from_label(character_name)]

        graph.add((character_individual, RDF.type, LOCAL.Character))
        graph.add((character_individual, RDFS.label, Literal(character_name, datatype=XSD.string)))
        
        if "pob" in result:
            pob_uri = result["pob"]["value"]
            pob_label = result["pobLabel"]["value"]
            pob_individual = LOCAL[local_name_from_label(pob_label)]

            graph.add((pob_individual, RDF.type, LOCAL.City))
            graph.add((pob_individual, RDFS.label, Literal(pob_label, datatype=XSD.string)))
            # Validate place-of-birth URIs before adding seeAlso links.
            pob_ref = make_valid_uriref(pob_uri)
            if pob_ref is not None:
                graph.add((pob_individual, RDFS.seeAlso, pob_ref))
                graph.add((character_individual, RDFS.seeAlso, pob_ref))
                graph.add((character_individual, LOCAL.originatesFrom, pob_individual))
        
        for word in result["instanceOfLabel"]["value"].lower().split(" "):
            if word in races:
                instance_of_uri = word.title()
                # print(f"Linking {character_name} / {character_individual} to race {instance_of_uri} from Wikidata")
                graph.add((character_individual, RDF.type, LOCAL[instance_of_uri]))
            
        if "occupationLabel" in result:
            occupation_label = result["occupationLabel"]["value"]
            occupation_key = occupation_label.lower()

            if occupation_key == "swordfighter":
                class_label = "Fighter"
            elif occupation_key == "priest":
                class_label = "Cleric"
            else:
                class_label = occupation_label.title()
                
            class_uri = result["occupation"]["value"]
            # Use the URI helper to validate and normalize external URIs before linking.
            class_uri_ref = make_valid_uriref(class_uri)
            graph.add((LOCAL[class_label], RDF.type, LOCAL.CharacterClass))
            graph.add((LOCAL[class_label], RDF.type, OWL.NamedIndividual))
            graph.add((LOCAL[class_label], RDFS.label, Literal(class_label, datatype=XSD.string)))
            if class_uri_ref is not None:
                graph.add((LOCAL[class_label], RDFS.seeAlso, class_uri_ref))
            graph.add((character_individual, LOCAL.hasClass, LOCAL[class_label]))
            
        book_uri = result["book"]["value"]
        book_label = result["bookLabel"]["value"]
        book_individual = LOCAL[local_name_from_label(book_label)]

        author_uri = result["author"]["value"]
        author_label = result["authorLabel"]["value"]
        author_individual = LOCAL[local_name_from_label(author_label)]

        graph.add((author_individual, RDF.type, LOCAL.Author))
        author_ref = make_valid_uriref(author_uri)
        if author_ref is not None:
            graph.add((author_individual, RDFS.seeAlso, author_ref))

        graph.add((book_individual, RDF.type, LOCAL.DndBook))
        graph.add((book_individual, RDFS.label, Literal(book_label, datatype=XSD.string)))
        book_ref = make_valid_uriref(book_uri)
        if book_ref is not None:
            graph.add((book_individual, RDFS.seeAlso, book_ref))
        graph.add((book_individual, LOCAL.hasAuthor, author_individual))

        graph.add((character_individual, LOCAL.appearsIn, book_individual))
        # Use validated URI helper for Wikidata links.
        wikidata_ref = make_valid_uriref(wikidata_uri)
        if wikidata_ref is not None:
            graph.add((character_individual, RDFS.seeAlso, wikidata_ref))


def add_from_dbpedia(graph: Graph) -> None:
    """Add race, class, and alignment data from DBpedia for each local character.

    Arguments:
    - graph (Graph): RDF graph to add with DBpedia-derived triples.

    Returns:
    - None: Mutates the graph in place.
    """
    
    dbpedia_query = """
            PREFIX dbo: <http://dbpedia.org/ontology/>
            PREFIX dbp: <http://dbpedia.org/property/>
            PREFIX dbr: <http://dbpedia.org/resource/>
            PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

            SELECT DISTINCT ?dbp_char ?label ?class ?race ?alignment WHERE {
            # Restrict results to entities belonging to the Forgotten Realms series
            ?dbp_char dbo:series dbr:Forgotten_Realms;
                        rdfs:label ?label .
                        
            FILTER(langMatches(lang(?label), "en"))
            
            OPTIONAL { ?dbp_char dbp:class ?class . }
            OPTIONAL { ?dbp_char dbp:race ?race . }
            OPTIONAL { ?dbp_char dbp:alignment ?alignment . }
            }
    """
    local_char_labels = fetch_characters(graph)
    alignments = ["good", "neutral", "evil", "lawful", "chaotic"]
    
    results = get_results(DBPEDIA_ENDPOINT_URL, dbpedia_query)
    
    print(f"{len(results['results']['bindings'])} DBpedia results returned for character augmentation query.")
    if len(results["results"]["bindings"]) == 0:
        raise ValueError("No DBpedia results found. Check the query and endpoint connectivity.")
    
    for result in results["results"]["bindings"]:
        label = result["label"]["value"]
        print(f"Adding data for {label} from DBpedia")
            
        char_uri = result["dbp_char"]["value"]
        char_name = local_name_from_label(label)
        
        dbpedia_ref = make_valid_uriref(char_uri)
        character_individual = LOCAL[char_name]
        graph.add((character_individual, RDFS.seeAlso, dbpedia_ref))
        if char_name.lower() not in [local_label.lower() for _, local_label in local_char_labels]:
            graph.add((character_individual, RDF.type, LOCAL.Character))
            graph.add((character_individual, RDFS.label, Literal(label, datatype=XSD.string)))
        
        if dbpedia_ref is None:
            # skip results we cannot safely reference
            continue
        
        if "alignment" in result:
            alignment_value = None
            if result["alignment"]["type"] == "uri":
                # Use last_path_segment to extract the fragment safely
                candidate = last_path_segment(result["alignment"]["value"]).lower()
                if any(alignment in candidate for alignment in alignments):
                    alignment_value = candidate
            else:
                alignment_value = result["alignment"]["value"]
                
            if alignment_value is not None:
                alignment_value = alignment_value.replace("%20", "_").replace(" ", "_").lower()
                graph.add((character_individual, RDF.type, LOCAL[alignment_value]))
        
        if "race" in result:
            if result["race"]["type"] == "uri":
                race_label = last_path_segment(result["race"]["value"])
                race_label = local_name_from_label(race_label)
                race_ref = make_valid_uriref(result["race"]["value"])
                graph.add((LOCAL[race_label], RDFS.seeAlso, race_ref))
            elif result["race"]["type"] == "literal":
                race_label = local_name_from_label(result["race"]["value"])
            
            # Attach a local typed-race to the character (use the local class name)
            graph.add((character_individual, RDF.type, LOCAL[race_label]))
            
        if "class" in result:
            class_val = result["class"]["value"]
            
            if "character" in class_val.lower():
                continue
            if "Mage" in class_val:
                class_val = class_val.replace("Mage", "Wizard")
            if result["class"]["type"] == "uri":
                # Extract the class name from the URI safely
                class_name = last_path_segment(class_val).split("_")[0].replace(",", "")
            else:
                class_name = class_val.split(" ")[0].replace(",", "")
            
            graph.add((LOCAL[class_name], RDF.type, LOCAL.CharacterClass))
            graph.add((LOCAL[class_name], RDF.type, OWL.NamedIndividual))
            graph.add((LOCAL[class_name], RDFS.label, Literal(class_name, datatype=XSD.string)))
            graph.add((character_individual, LOCAL.hasClass, LOCAL[class_name]))
            if "later" in class_val.lower():
                class_name = class_val.split(" ")[-1].strip()
                graph.add((LOCAL[class_name], RDF.type, LOCAL.CharacterClass))
                graph.add((LOCAL[class_name], RDF.type, OWL.NamedIndividual))
                graph.add((LOCAL[class_name], RDFS.label, Literal(class_name, datatype=XSD.string)))
                graph.add((character_individual, LOCAL.hasClass, LOCAL[class_name]))


def get_wiki_lore(page_name: str) -> Graph | None:
    """Fetch the RDF export for a D&D Wiki page into a temporary graph.

    Arguments:
    - page_name (str): D&D Wiki page title to fetch.

    Returns:
    - Graph | None: Parsed RDF graph if fetch succeeds, otherwise None.
    """
    clean_name = urllib.parse.quote(page_name, safe="")
    url = f"https://dnd-wiki.org/wiki/Special:ExportRDF/{clean_name}"
    temp_graph = Graph()

    try:
        temp_graph.parse(url, format="xml")
        print(f"Successfully fetched lore for {page_name}")
        return temp_graph
    except Exception as exc:
        print(f"Error fetching wiki data: {exc}")
        return None


def query_local_classes(graph: Graph) -> Iterable[tuple[str, URIRef]]:
    """Yield each local D&D class label and its corresponding class URI.

    Arguments:
    - graph (Graph): RDF graph to query.

    Returns:
    - Iterable[tuple[str, URIRef]]: Class label and URI pairs.
    """
    query = """
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        SELECT ?class ?label WHERE {
            ?class rdf:type <http://www.jonathanoferraro.com/ontologies/2026/4/dnd-books-ontology#CharacterClass> .
            ?class rdfs:label ?label .
        }
    """
    classes = graph.query(query)
    
    for row in classes:
        yield str(row.label), row["class"]


def add_from_dnd_wiki(graph: Graph) -> None:
    """Import class-related datatype properties from D&D Wiki RDF exports.

    Arguments:
    - graph (Graph): RDF graph to add with D&D Wiki class properties.

    Returns:
    - None: Mutates the graph in place.
    """
    print("Querying local classes for D&D Wiki augmentation...")
    for class_label, _class_uri in query_local_classes(graph):
        c_page = f"{class_label}_(One)"
        
        graph_wiki = get_wiki_lore(c_page)
        
        if graph_wiki is None:
            print(f"Skipping augmentation for {c_page} due to fetch error.")
            continue

        # Build a local URI for the class and a properly-encoded DNDWIKI subject URI.
        local_char_uri = LOCAL[c_page.replace(" ", "_").replace("_(One)", "")]

        encoded_name = urllib.parse.quote(c_page, safe="_").replace("%28", "(").replace("%29", ")")
        subject_uri = DNDWIKI[wiki_subject_fragment(encoded_name)]

        for s, p, o in graph_wiki.triples((subject_uri, None, None)):
            if p.startswith(str(PROP)) and isinstance(o, Literal):
                if (p, RDF.type, OWL.DatatypeProperty) not in graph:
                    graph.add((p, RDF.type, OWL.DatatypeProperty))
                graph.add((local_char_uri, p, o))  # Add to graph with correct property
                    

def run_wikidata_stage(graph: Graph, context: OntologyBuildContext) -> None:
    """Run the Wikidata population stage and write the first added ontology.

    Arguments:
    - graph (Graph): RDF graph to populate and serialize.
    - context (OntologyBuildContext): Shared pipeline state for stage outputs.

    Returns:
    - None: Mutates graph/context and writes an output file.
    """
    context.wikidata_results = fetch_wikidata_results()
    populate_from_wikidata(graph, context.wikidata_results)
    # write_graph_to_file(graph, OUTPUT_DIR / "ferraro_mini_project_stage_1.owl")


def run_dbpedia_stage(graph: Graph) -> None:
    """Run the DBpedia augmentation stage and write the second augmented ontology.

    Arguments:
    - graph (Graph): RDF graph to add and serialize.

    Returns:
    - None: Mutates graph and writes an output file.
    """
    add_from_dbpedia(graph)
    # write_graph_to_file(graph, OUTPUT_DIR / "ferraro_mini_project_stage_2.owl")


def run_dndwiki_stage(graph: Graph) -> None:
    """Run the D&D Wiki augmentation stage and write the third augmented ontology.

    Arguments:
    - graph (Graph): RDF graph to add and serialize.

    Returns:
    - None: Mutates graph and writes an output file.
    """
    print("Starting D&D Wiki augmentation stage...")
    add_from_dnd_wiki(graph)
    write_graph_to_file(graph, OUTPUT_DIR / "ferraro_mini_project_final.owl")


def main() -> None:
    """Run the requested ontology build stages and return a process exit code.

    Returns:
    - int: Process exit code (0 on success).
    """
    context = OntologyBuildContext()
    ensure_output_directory()
    graph = build_graph()
    run_wikidata_stage(graph, context)
    run_dbpedia_stage(graph)
    run_dndwiki_stage(graph)

    return 0


if __name__ == "__main__":
	raise SystemExit(main())
