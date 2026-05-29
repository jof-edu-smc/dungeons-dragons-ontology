# Dungeons Dragons Ontology
NOTE: Waiting for academic grading to complete before publicly releasing code.

## Summary
The domain of this ontology serves to demonstrate how a semantic graph can fill a gap between character facts and game mechanics in TTRPGs, video games, and Natural Language Processing (NLP). Its assertions and individuals are characters, and novels within the Dungeons & Dragons universe published by Wizards of the Coast, with a primary focus on the works written by R.A. Salvatore. These works contain many characters within the Forgotten Realms lore who possess diverse backgrounds, heritages, and narrative arcs. Consequently, these characters frequently serve as Non-Player Characters (NPCs) in Dungeons & Dragons Table-Top Role-Playing Games (TTRPGs). In this type of in-person game, players create and role-play their own characters, complete with unique backstories, relationships, tools, weapons, and skills derived from a predefined set of rules. The players interact with NPCs managed by the Game Master (GM). They are responsible for knowing the world, maintaining the basic framework of the story, and narrating the adventure. Great NPCs enable player immersion. In game development, machine-understandable semantics can enhance NPC mechanics, and an NPC’s individual knowledge in video game design, and computational tools for TTPRGs.

# Code Execution 

Environment & Included Files: Execution requires an active internet connection and the rdflib and SPARQLWrapper Python packages. The project submission includes: **./populate-ontology/ferraro_mini_project.owl** (the base ontology), **./populate-ontology/populate_ontology.py** (the primary extraction and fusion script), sample_queries.ipynb (for query execution), and query.json (a Wikidata backup file).

By default, executing populate_ontology.py loads the base ontology, extracts and fuses data from Wikidata, DBpedia, and the D&D Wiki, and writes the fully populated graph to **ferraro_mini_project_final.owl**.

```
# With dependencies and ferraro_mini_project.owl in root dir
# Generate the populated A-Box:
$ python populate_ontology . py

# Execute the competency queries:
$ python sample_queries . py

``` 
### Backup Query for data population
Due to the aggressive rate-limiting issue discussed in the Challenges section, a manual override is available. Uncomment the code snippet shown in Listing 4, located at line 148 in populate_ontology.py.
```
if WIKIDATA_ENDPOINT_URL in endpoint_url :
    return wikidata_fallback ( " CUSTOM FALLBACK " )
else :
    return sparql . query () . convert ()
```