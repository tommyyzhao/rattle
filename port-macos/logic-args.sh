# Sourced from build/tree: sets `logic` to the options that name the logic's libraries.
# seed/logic.txt has each library's folder, and the line of hashes that Rattle's own build writes for it.
cp ../../seed/logic.txt ../logic.txt; grep -v ^FOLDER ../logic.txt > ../logic-hashes
logic=(--logic-hashes ../logic-hashes)
while read -r _ name folder; do logic+=(--logic "$name=$folder"); done < <(grep ^FOLDER ../logic.txt)
